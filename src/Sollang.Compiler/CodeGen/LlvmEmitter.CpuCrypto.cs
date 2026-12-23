using Sollang.Compiler.Semantics;
using Sollang.Compiler.Shared;

namespace Sollang.Compiler.CodeGen;

internal sealed partial class LlvmEmitter
{
    private bool _usesAes128CpuSpecialization;
    private bool _usesGHashCpuSpecialization;
    private bool _usesSha256CpuSpecialization;
    private const TargetFeature GHashFeatures = TargetFeature.Sse2 | TargetFeature.Aes | TargetFeature.Pclmulqdq;
    private const TargetFeature Sha256Features = TargetFeature.Sse2 | TargetFeature.Sha;
    private bool CpuIsArm64 => _targetContract.Architecture == TargetArchitecture.Arm64;
    private TargetFeature Aes128Features => CpuIsArm64 ? TargetFeature.Neon | TargetFeature.Aes : TargetFeature.Aes;

    private bool AllowsCpuSpecialization(TargetArchitecture architecture, TargetFeature features)
    {
        var available = (_targetContract.RequiredFeatures | _targetContract.AllowedFeatures)
            & ~_targetContract.ForbiddenFeatures;
        return _targetContract.Architecture == architecture
            && _targetContract.DispatchPolicy == CpuDispatchPolicy.RuntimeDetect
            && (available & features) == features;
    }

    private bool IsAes128CpuSpecialization(BoundFunction function)
    {
        return AllowsCpuSpecialization(CpuIsArm64 ? TargetArchitecture.Arm64 : TargetArchitecture.X86_64, Aes128Features)
            && string.Equals(
                CanonicalFunctionName(function),
                "std.crypto.aes128.Key.encryptBlock",
                StringComparison.Ordinal)
            && !function.IsAsync
            && function.InputType is { } receiverType
            && _program.Types.IsStruct(receiverType)
            && string.Equals(
                _program.Types.GetStruct(receiverType).Name,
                "std.crypto.aes128.Key",
                StringComparison.Ordinal)
            && function.AdditionalParameters is { Count: 1 }
            && CapturedBindingsForFunction(function).Count == 0
            && _program.Types.IsStaticArray(function.ReturnType);
    }

    private bool IsGHashCpuSpecialization(BoundFunction function)
    {
        return AllowsCpuSpecialization(TargetArchitecture.X86_64, GHashFeatures)
            && function.IsStandardLibrary
            && !function.IsLocal
            && !function.IsAsync
            && CanonicalFunctionName(function) == "std.crypto.aes128_gcm.multiply"
            && function.InputOwnership == BoundFunctionInputOwnership.Default
            && function.InputType is { } left && IsFixedCpuArray(left, BoundType.UInt8, 16)
            && function.AdditionalParameters is [{ Ownership: BoundFunctionInputOwnership.Default, Type: var right }]
            && IsFixedCpuArray(right, BoundType.UInt8, 16)
            && IsFixedCpuArray(function.ReturnType, BoundType.UInt8, 16)
            && CapturedBindingsForFunction(function).Count == 0;
    }

    private bool IsSha256CpuSpecialization(BoundFunction function)
    {
        return AllowsCpuSpecialization(TargetArchitecture.X86_64, Sha256Features)
            && function.IsStandardLibrary
            && !function.IsLocal
            && !function.IsAsync
            && CanonicalFunctionName(function) == "std.crypto.sha256.compress"
            && function.ReturnType == BoundType.Unit
            && function.InputOwnership == BoundFunctionInputOwnership.MutableBorrow
            && function.InputType is { } state && IsFixedCpuArray(state, BoundType.UInt64, 8)
            && function.AdditionalParameters is [
                { Ownership: BoundFunctionInputOwnership.Default, Type: var block },
                { Ownership: BoundFunctionInputOwnership.Default, Type: var constants }]
            && IsFixedCpuArray(block, BoundType.UInt8, 64)
            && _program.Types.IsSlice(constants)
            && _program.Types.GetSliceElement(constants) == BoundType.UInt64
            && CapturedBindingsForFunction(function).Count == 0;
    }

    /// <summary>
    /// The language has no bitwise operators, so std.crypto.bits spells these
    /// operations as arithmetic loops. One instruction gives the same result
    /// on every target, and its duration does not depend on the operands.
    /// </summary>
    private bool IsWordBitOperation(BoundFunction function, out string operation)
    {
        operation = "";
        if (!function.IsStandardLibrary || function.IsLocal || function.IsAsync
            || function.InputOwnership != BoundFunctionInputOwnership.Default
            || function.InputType is not { } word
            || (word != BoundType.UInt32 && word != BoundType.UInt64)
            || function.ReturnType != word)
        {
            return false;
        }

        var parameters = function.AdditionalParameters ?? [];
        operation = (CanonicalFunctionName(function), word == BoundType.UInt64) switch
        {
            ("std.crypto.bits.UInt32.xor", false) or ("std.crypto.bits.UInt64.xor64", true) => "xor",
            ("std.crypto.bits.UInt32.and", false) or ("std.crypto.bits.UInt64.and64", true) => "and",
            ("std.crypto.bits.UInt32.powerOfTwo", false) or ("std.crypto.bits.UInt64.powerOfTwo64", true) => "shl",
            _ => ""
        };
        return operation switch
        {
            "" => false,
            "shl" => parameters.Count == 0,
            _ => parameters is [{ Ownership: BoundFunctionInputOwnership.Default, Type: var right }] && right == word
        } && CapturedBindingsForFunction(function).Count == 0;
    }

    private void EmitWordBitOperation(BoundFunction function, string operation)
    {
        var type = LlvmType(function.ReturnType);
        EmitFunctionLine($"{FunctionRuntimeContextPolicy.FunctionDefinitionPrefix()}{type} {SymbolForFunction(function)}({ParameterListForFunction(function)}) alwaysinline {{");
        EmitFunctionLine("entry:");
        if (operation == "shl")
        {
            // The arithmetic definition doubles 1 and wraps to 0 past the word.
            EmitFunctionLine($"  %in_word = icmp ult {type} %it, {(function.ReturnType == BoundType.UInt64 ? 64 : 32)}");
            EmitFunctionLine($"  %count = select i1 %in_word, {type} %it, {type} 0");
            EmitFunctionLine($"  %power = shl {type} 1, %count");
            EmitFunctionLine($"  %result = select i1 %in_word, {type} %power, {type} 0");
        }
        else
        {
            EmitFunctionLine($"  %result = {operation} {type} %it, %arg_0");
        }
        EmitFunctionLine($"  ret {type} %result");
        EmitFunctionLine("}");
        EmitFunctionLine();
    }

    private bool IsFixedCpuArray(BoundType type, BoundType element, int length)
    {
        return _program.Types.IsStaticArray(type)
            && _program.Types.GetStaticArray(type) is { } array
            && array.ElementType == element
            && array.FixedLength == length;
    }

    private bool TryEmitCpuSpecializedFunction(BoundFunction function)
    {
        if (IsWordBitOperation(function, out var bitOperation))
        {
            EmitWordBitOperation(function, bitOperation);
            return true;
        }

        if (IsSha256CpuSpecialization(function))
        {
            EmitSha256FunctionSet(function);
            return true;
        }

        if (IsGHashCpuSpecialization(function))
        {
            EmitGHashFunctionSet(function);
            return true;
        }

        if (!IsAes128CpuSpecialization(function)
            || function.InputType is not { } receiverType
            || function.AdditionalParameters is not { Count: 1 } parameters)
        {
            return false;
        }

        EmitAes128FunctionSet(function, receiverType, parameters[0].Type);
        return true;
    }

    private void EmitAes128FunctionSet(
        BoundFunction function,
        BoundType receiverType,
        BoundType inputType)
    {
        var symbol = SymbolForFunction(function);
        var portableSymbol = symbol + "_portable";
        var acceleratedSymbol = symbol + (CpuIsArm64 ? "_arm64" : "_x86");
        var returnType = LlvmType(function.ReturnType);
        var receiverLlvmType = LlvmType(receiverType);
        var inputLlvmType = LlvmType(inputType);
        var parameters = ParameterListForFunction(function);
        var arguments = FunctionRuntimeContext.Parameters + ", "
            + $"{receiverLlvmType} %it, {inputLlvmType} %arg_0";

        EmitStructFunction(function, portableSymbol);

        if (!CpuIsArm64)
        {
            EmitFunctionLine("declare <2 x i64> @llvm.x86.aesni.aesenc(<2 x i64>, <2 x i64>)");
            EmitFunctionLine("declare <2 x i64> @llvm.x86.aesni.aesenclast(<2 x i64>, <2 x i64>)");
            EmitFunctionLine();
        }

        EmitFunctionLine($"define internal {returnType} {acceleratedSymbol}({parameters}) #1 {{");
        EmitFunctionLine("entry:");
        EmitFunctionLine($"  %expanded_slice = extractvalue {receiverLlvmType} %it, 0");
        EmitFunctionLine("  %expanded = extractvalue %sollang.dynamic_int_array %expanded_slice, 0");
        // The kernel implements the 10-round AES-128 schedule only; other
        // schedule lengths, such as AES-256, use the portable rounds.
        EmitFunctionLine("  %expanded_length = extractvalue %sollang.dynamic_int_array %expanded_slice, 1");
        EmitFunctionLine("  %aes128_schedule = icmp eq i64 %expanded_length, 176");
        EmitFunctionLine("  br i1 %aes128_schedule, label %accelerated, label %portable");
        EmitFunctionLine("portable:");
        EmitFunctionLine($"  %portable_result = tail call {returnType} {portableSymbol}({arguments})");
        EmitFunctionLine($"  ret {returnType} %portable_result");
        EmitFunctionLine("accelerated:");
        EmitFunctionLine($"  %input = extractvalue {inputLlvmType} %arg_0, 0");
        EmitFunctionLine("  %output = call ptr @sollang_alloc(i64 16)");
        EmitFunctionLine("  %allocated = icmp ne ptr %output, null");
        EmitFunctionLine("  br i1 %allocated, label %encrypt, label %allocation_failed");
        EmitFunctionLine("allocation_failed:");
        EmitFunctionLine("  call void @llvm.trap()");
        EmitFunctionLine("  unreachable");
        EmitFunctionLine("encrypt:");
        if (CpuIsArm64)
        {
            EmitFunctionLine("  call void @sollang_aes128_arm64_encrypt_block(ptr %expanded, ptr %input, ptr %output)");
        }
        else
        {
            EmitAes128X86Rounds();
        }
        EmitFunctionLine($"  %result0 = insertvalue {returnType} poison, ptr %output, 0");
        EmitFunctionLine($"  %result = insertvalue {returnType} %result0, i64 16, 1");
        EmitFunctionLine($"  ret {returnType} %result");
        EmitFunctionLine("}");
        EmitFunctionLine();

        EmitCpuDispatch(symbol, acceleratedSymbol, returnType, parameters, arguments, "@sollang_aes128_selected", Aes128Features);
    }

    private void EmitAes128X86Rounds()
    {
        EmitFunctionLine("  %input_value = load <2 x i64>, ptr %input, align 1");
        EmitFunctionLine("  %round0 = load <2 x i64>, ptr %expanded, align 1");
        EmitFunctionLine("  %state0 = xor <2 x i64> %input_value, %round0");
        for (var round = 1; round < 10; round++)
        {
            var previousRound = round - 1;
            var keyOffset = round * 16;
            EmitFunctionLine($"  %key{round}_ptr = getelementptr i8, ptr %expanded, i64 {keyOffset}");
            EmitFunctionLine($"  %key{round} = load <2 x i64>, ptr %key{round}_ptr, align 1");
            EmitFunctionLine($"  %state{round} = call <2 x i64> @llvm.x86.aesni.aesenc(<2 x i64> %state{previousRound}, <2 x i64> %key{round})");
        }
        EmitFunctionLine("  %key10_ptr = getelementptr i8, ptr %expanded, i64 160");
        EmitFunctionLine("  %key10 = load <2 x i64>, ptr %key10_ptr, align 1");
        EmitFunctionLine("  %state10 = call <2 x i64> @llvm.x86.aesni.aesenclast(<2 x i64> %state9, <2 x i64> %key10)");
        EmitFunctionLine("  store <2 x i64> %state10, ptr %output, align 1");
    }

    private void EmitGHashFunctionSet(BoundFunction function)
    {
        var symbol = SymbolForFunction(function);
        var blockType = LlvmType(function.ReturnType);
        var parameters = ParameterListForFunction(function);
        var arguments = FunctionRuntimeContext.Parameters + ", "
            + $"{blockType} %it, {blockType} %arg_0";

        EmitStructFunction(function, symbol + "_portable");
        EmitFunctionLine($"define internal {blockType} {symbol}_x86({parameters}) #2 {{");
        EmitFunctionLine("entry:");
        EmitFunctionLine($"  %left = extractvalue {blockType} %it, 0");
        EmitFunctionLine($"  %right = extractvalue {blockType} %arg_0, 0");
        EmitFunctionLine("  %output = call ptr @sollang_alloc(i64 16)");
        EmitFunctionLine("  %allocated = icmp ne ptr %output, null");
        EmitFunctionLine("  br i1 %allocated, label %multiply, label %allocation_failed");
        EmitFunctionLine("allocation_failed:");
        EmitFunctionLine("  call void @llvm.trap()");
        EmitFunctionLine("  unreachable");
        EmitFunctionLine("multiply:");
        EmitFunctionLine("  call void @sollang_ghash_clmul_block(ptr %left, ptr %right, ptr %output)");
        EmitFunctionLine($"  %result0 = insertvalue {blockType} poison, ptr %output, 0");
        EmitFunctionLine($"  %result = insertvalue {blockType} %result0, i64 16, 1");
        EmitFunctionLine($"  ret {blockType} %result");
        EmitFunctionLine("}");
        EmitFunctionLine();

        EmitCpuDispatch(symbol, symbol + "_x86", blockType, parameters, arguments, "@sollang_ghash_selected", GHashFeatures);
    }

    private void EmitCpuDispatch(
        string symbol, string acceleratedSymbol, string returnType, string parameters, string arguments, string slot, TargetFeature features)
    {
        var mask = (ulong)features;
        var callResult = returnType == "void" ? "" : "%result = ";
        var returnValue = returnType == "void" ? "ret void" : $"ret {returnType} %result";
        EmitFunctionLine($"{slot} = internal global ptr {symbol}_resolve, align 8");
        EmitFunctionLine($"define internal {returnType} {symbol}_resolve({parameters}) {{");
        EmitFunctionLine("entry:");
        EmitFunctionLine("  %features = call i64 @sollang_cpu_features_once()");
        EmitFunctionLine($"  %required = and i64 %features, {mask}");
        EmitFunctionLine($"  %supported = icmp eq i64 %required, {mask}");
        EmitFunctionLine($"  %selected = select i1 %supported, ptr {acceleratedSymbol}, ptr {symbol}_portable");
        EmitFunctionLine($"  store atomic ptr %selected, ptr {slot} monotonic, align 8");
        EmitFunctionLine($"  {callResult}tail call {returnType} %selected({arguments})");
        EmitFunctionLine("  " + returnValue);
        EmitFunctionLine("}");
        EmitFunctionLine();

        EmitFunctionLine($"{FunctionRuntimeContextPolicy.FunctionDefinitionPrefix()}{returnType} {symbol}({parameters}) {{");
        EmitFunctionLine("entry:");
        EmitFunctionLine($"  %selected = load atomic ptr, ptr {slot} monotonic, align 8");
        EmitFunctionLine($"  {callResult}tail call {returnType} %selected({arguments})");
        EmitFunctionLine("  " + returnValue);
        EmitFunctionLine("}");
        EmitFunctionLine();
    }

    private void EmitSha256FunctionSet(BoundFunction function)
    {
        var symbol = SymbolForFunction(function);
        var parameters = ParameterListForFunction(function);
        var arguments = FunctionRuntimeContext.Parameters
            + ", %sollang.int_slice %it, %sollang.int_slice %arg_0, %sollang.int_slice %arg_1";
        EmitUnitFunction(function, symbol + "_portable");
        EmitFunctionLine($"define internal void {symbol}_x86({parameters}) #3 {{");
        EmitFunctionLine("entry:");
        EmitFunctionLine("  %state = extractvalue %sollang.int_slice %it, 0");
        EmitFunctionLine("  %block = extractvalue %sollang.int_slice %arg_0, 0");
        EmitFunctionLine("  %constants = extractvalue %sollang.int_slice %arg_1, 0");
        EmitFunctionLine("  tail call void @sollang_sha256_x64_compress(ptr %state, ptr %block, ptr %constants)");
        EmitFunctionLine("  ret void");
        EmitFunctionLine("}");
        EmitFunctionLine();
        EmitCpuDispatch(symbol, symbol + "_x86", "void", parameters, arguments, "@sollang_sha256_selected", Sha256Features);
    }
}
