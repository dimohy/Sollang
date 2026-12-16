using System.Globalization;
using System.Text;
using Sollang.Compiler.Diagnostics;
using Sollang.Compiler.Semantics;
using Sollang.Compiler.Syntax;

namespace Sollang.Compiler.CodeGen;

internal sealed partial class LlvmEmitter
{
    private void EmitGlobalLine(string line = "")
    {
        _activeGlobals.WriteLine(line);
    }

    private void EmitGlobalBlock(string block)
    {
        _activeGlobals.Write(EnsureTrailingNewLine(block));
    }

    private void EmitFunctionLine(string line = "")
    {
        _activeFunctions.WriteLine(line);
        if (line.EndsWith(':'))
        {
            _currentBlockTerminated = false;
        }
    }

    private void EmitFunctionBlock(string block)
    {
        _activeFunctions.Write(EnsureTrailingNewLine(block));
    }

    private void EmitPlatformGlobalBlock(Action<StringBuilder> emit)
    {
        var block = new StringBuilder();
        emit(block);
        EmitGlobalBlock(block.ToString());
    }

    private void EmitPlatformFunctionBlock(Action<StringBuilder> emit)
    {
        var block = new StringBuilder();
        emit(block);
        EmitFunctionBlock(block.ToString());
    }

    private static string EnsureTrailingNewLine(string block)
    {
        return block.EndsWith(Environment.NewLine, StringComparison.Ordinal)
            ? block
            : block + Environment.NewLine;
    }

    private bool TryResolveFunction(IReadOnlyList<string> path, out BoundFunction function)
    {
        var name = string.Join('.', path);
        if (!name.Contains('.', StringComparison.Ordinal)
            && _currentFunction is { ModuleName.Length: > 0 } currentFunction
            && _currentFunctions.TryGetValue(currentFunction.ModuleName + "." + name, out function!))
        {
            return true;
        }

        return _currentFunctions.TryGetValue(name, out function!);
    }

    private bool TryResolveCalledFunction(CallExpression call, out BoundFunction function)
    {
        return _program.ResolvedGenericCalls.TryGetValue(call, out function!)
            || TryResolveFunction(call.Path, out function);
    }

    private bool TryResolveFlowTargetFunction(
        FlowTarget target,
        BoundType? sourceType,
        out BoundFunction function)
    {
        var path = string.Join('.', target.Path);
        return (sourceType is { } receiverType
                && TryResolveInstanceMethod(receiverType, path, out function!))
            || _program.ResolvedGenericCalls.TryGetValue(target, out function!)
            || TryResolveFunction(target.Path, out function!);
    }

    private static IReadOnlyDictionary<string, BoundFunction> CreateFunctionScope(
        IReadOnlyDictionary<string, BoundFunction> parentFunctions,
        IReadOnlyDictionary<string, BoundFunction> localFunctions)
    {
        if (localFunctions.Count == 0)
        {
            return parentFunctions;
        }

        var functions = new Dictionary<string, BoundFunction>(parentFunctions, StringComparer.Ordinal);
        foreach (var (name, function) in localFunctions)
        {
            functions[name] = function;
        }

        return functions;
    }

    private IReadOnlyDictionary<string, BoundFunction> FunctionScope(BoundFunction function)
    {
        return _functionScopes.TryGetValue(function, out var scope)
            ? scope
            : CreateFunctionScope(_program.Functions, function.LocalFunctions);
    }

    private RuntimeValue ResolveLocal(string name)
    {
        var value = _locals.TryGetValue(name, out var local)
            ? local
            : throw new SollangException($"unknown runtime binding '{name}' while emitting '{_currentFunction?.Name ?? "main"}'");

        if (_readonlyCaptureBorrowPointers.TryGetValue(name, out var capturePointer))
        {
            var referenceType = _program.Types.GetOrAddReference(value.Type);
            return LoadReference(new RuntimeReference(referenceType, value.Type, capturePointer));
        }
        if (_mutableStructSlots.TryGetValue(name, out var pointer))
        {
            var loaded = NextTemp("mutable_struct");
            EmitLoad(loaded, LlvmStructType(value.Type), pointer, 8);
            return new RuntimeStruct(value.Type, loaded);
        }
        if (_mutableScalarSlots.TryGetValue(name, out var scalarPointer))
        {
            var loaded = NextTemp("mutable_scalar");
            EmitLoad(loaded, LlvmType(value.Type), scalarPointer, RuntimeAlignment(value.Type));
            return DematerializeAggregateValue(value.Type, loaded);
        }

        return LoadMutableContainer(name, value);
    }

    private RuntimeValue EmitYield(
        RuntimeValue value,
        IReadOnlyList<RuntimeValue> additionalValues,
        RuntimeBlockInvocation invocation)
    {
        var blockFunctionLocals = CaptureLocals();
        var blockFunctionFunctions = _currentFunctions;
        var blockFunction = _currentFunction;
        var producerSnapshots = _asyncScopeSnapshots.ToArray();
        var producerLoops = _loopContexts.ToArray();
        RuntimeCallbackLoopBoundary? callbackBoundary = null;
        var preserveProducer = _activeAsyncCfg is not null;
        RestoreLocals(invocation.CallerLocals);
        var callbackOuterLocals = CaptureLocals();
        _locals[invocation.ItemName] = value;
        if (invocation.OwnsItem && _streamResultTransfers.TryGetValue(value, out var transferFlag))
        {
            // A forwarded item shares the original cleanup obligation. A
            // consuming move clears the flag via RemoveLocal.
            _borrowedOwnedLocals.Add(invocation.ItemName);
            _borrowedOwnedTransferFlags[invocation.ItemName] = transferFlag;
        }
        if (additionalValues.Count != invocation.AdditionalItems.Count)
        {
            throw new SollangException(
                $"block callback expects {invocation.AdditionalItems.Count} additional value(s)");
        }
        for (var index = 0; index < additionalValues.Count; index++)
        {
            var item = invocation.AdditionalItems[index];
            EnsureRuntimeType(additionalValues[index], item.Type, item.Name);
            _locals[item.Name] = additionalValues[index];
        }
        var yieldedBlockLocals = invocation.OwnsItem
            ? callbackOuterLocals
            : CaptureLocals();
        _currentFunctions = invocation.CallerFunctions;
        _currentFunction = invocation.CallerFunction;
        if (!invocation.OwnsItem)
        {
            var authority = invocation.LoopAuthority
                ?? throw new SollangException("block callback has no lexical loop authority");
            callbackBoundary = new RuntimeCallbackLoopBoundary(
                authority, blockFunctionLocals, producerSnapshots,
                invocation.CallerLocals, invocation.CallerAsyncScopes ?? []);
            _callbackLoopBoundaries.Push(callbackBoundary);
            _loopContexts.Clear();
            foreach (var loop in authority.Loops.Reverse()) _loopContexts.Push(loop);
        }
        var adjustedLoopContext = false;
        if (invocation.OwnsItem && _loopContexts.TryPeek(out var activeLoop))
        {
            var callbackLoop = activeLoop with { OuterScope = callbackOuterLocals };
            _loopContexts.Push(callbackLoop);
            adjustedLoopContext = true;
            if (activeLoop.StreamSourceCallerDepth >= 0)
            {
                var sourceCallers = _streamProducerCallers
                    .Take(_streamProducerCallers.Count - activeLoop.StreamSourceCallerDepth);
                callbackBoundary = new RuntimeCallbackLoopBoundary(
                    new RuntimeCallbackLoopAuthority(
                        [callbackLoop], invocation.LoopAuthority?.HiddenScopes ?? []),
                    blockFunctionLocals,
                    producerSnapshots.Concat(sourceCallers).ToArray(),
                    invocation.CallerLocals, invocation.CallerAsyncScopes ?? []);
                _callbackLoopBoundaries.Push(callbackBoundary);
            }
        }
        RuntimeValue result = RuntimeUnit.Instance;
        if (preserveProducer)
        {
            _asyncHiddenScopes.Push(new AsyncHiddenScope(blockFunctionLocals, producerSnapshots));
            _asyncScopeSnapshots.Clear();
            foreach (var scope in (invocation.CallerAsyncScopes ?? []).Reverse())
                _asyncScopeSnapshots.Push(scope);
        }
        try
        {
            if (invocation.ResultType == BoundType.Unit)
            {
                EmitStatements(invocation.Body);
                if (!_currentBlockTerminated)
                {
                    DropOwnedLocalsCreatedSince(yieldedBlockLocals, transferredOwnerName: null);
                }
            }
            else
            {
                if (invocation.Body.Count == 0
                    || invocation.Body[^1] is not ExpressionStatement callbackResult)
                {
                    throw new SollangException("result-producing block callback requires a final expression");
                }

                EmitStatements(invocation.Body.Take(invocation.Body.Count - 1).ToArray());
                if (!_currentBlockTerminated)
                {
                    result = EmitExpression(callbackResult.Expression);
                    EnsureRuntimeType(result, invocation.ResultType, "block callback");
                    var transferredOwnerName = IsOwnedContainerRuntimeValue(result)
                        ? GetBlockResultTransferredOwnerName(callbackResult.Expression)
                        : null;
                    DropOwnedLocalsCreatedSince(
                        yieldedBlockLocals,
                        transferredOwnerName,
                        callbackResult.Expression);
                }
            }
        }
        finally
        {
            if (callbackBoundary is not null)
            {
                if (!ReferenceEquals(_callbackLoopBoundaries.Pop(), callbackBoundary))
                    throw new SollangException("block callback lexical boundary stack diverged");
                if (!invocation.OwnsItem)
                {
                    _loopContexts.Clear();
                    foreach (var loop in producerLoops.Reverse()) _loopContexts.Push(loop);
                }
            }
            if (preserveProducer)
            {
                _asyncHiddenScopes.Pop();
                _asyncScopeSnapshots.Clear();
                foreach (var scope in producerSnapshots.Reverse())
                    _asyncScopeSnapshots.Push(scope);
            }
            if (adjustedLoopContext)
            {
                _loopContexts.Pop();
            }
            _currentFunctions = blockFunctionFunctions;
            _currentFunction = blockFunction;
            RestoreLocals(blockFunctionLocals);
        }

        return result;
    }

    // Stream stages execute synchronously. Forwarding a value retains its
    // identity, whereas an independently constructed result gets a new owner.
    private readonly Dictionary<RuntimeValue, string> _streamResultTransfers =
        new(ReferenceEqualityComparer.Instance);

    private void EmitOwnedStreamResult(RuntimeValue value, RuntimeStreamSink sink)
    {
        var retained = NextTemp("stream_result_owned");
        EmitAlloca(retained, "i1", 1);
        EmitStore("i1", "true", retained, 1);
        var cleanup = new TerminatingOwnedCleanupObligation(
            ++_nextOwnedCleanupBindingId, null, value, retained, null);
        _terminatingOwnedCleanupObligations.Add(cleanup);
        _streamResultTransfers.Add(value, retained);
        try
        {
            EmitStreamValue(value, sink);
            if (!_currentBlockTerminated)
                DropTerminatingOwnedCleanupObligation(cleanup);
        }
        finally
        {
            _streamResultTransfers.Remove(value);
            _terminatingOwnedCleanupObligations.Remove(cleanup);
        }
    }

    private void EmitStreamValue(RuntimeValue value, RuntimeStreamSink sink)
    {
        switch (sink)
        {
            case RuntimeStreamConsumer consumer:
                _ = EmitYield(value, [], consumer.Invocation);
                return;
            case RuntimeStreamStage stage:
                var preserveStageArguments = stage.AdditionalArgumentNames is { Count: > 0 };
                if (preserveStageArguments)
                    _asyncHiddenScopes.Push(new AsyncHiddenScope(stage.CallSite.Locals, []));
                try
                {
                    EmitUserBlockFunctionCall(
                        stage.Call with { ResultName = null, ResultIsSynthetic = false },
                        stage.Function,
                        stage.Next,
                        streamedArgument: value,
                        callSite: stage.CallSite,
                        streamedAdditionalArguments: ResolveAsyncStreamArguments(
                            stage.CallSite, stage.AdditionalArguments, stage.AdditionalArgumentNames));
                }
                finally
                {
                    if (preserveStageArguments)
                        _asyncHiddenScopes.Pop();
                }
                return;
            case RuntimeUserStreamStage stage:
                EmitUserStreamStage(value, stage);
                return;
            case RuntimeStreamTerminalStage terminal:
                var preserveTerminalArguments = terminal.AdditionalArgumentNames is { Count: > 0 };
                if (preserveTerminalArguments)
                    _asyncHiddenScopes.Push(new AsyncHiddenScope(terminal.CallSite.Locals, []));
                try
                {
                    EmitUserBlockFunctionCall(
                        terminal.Call with { ResultName = null, ResultIsSynthetic = false },
                        terminal.Function,
                        streamedArgument: value,
                        callSite: terminal.CallSite,
                        streamedAdditionalArguments: ResolveAsyncStreamArguments(
                            terminal.CallSite, terminal.AdditionalArguments, terminal.AdditionalArgumentNames));
                }
                finally
                {
                    if (preserveTerminalArguments)
                        _asyncHiddenScopes.Pop();
                }
                return;
            default:
                throw new SollangException("unknown runtime stream sink");
        }
    }

    private IReadOnlyList<RuntimeValue> ResolveAsyncStreamArguments(
        RuntimeStreamCallSite callSite,
        IReadOnlyList<RuntimeValue> arguments,
        IReadOnlyList<string>? names)
    {
        if (names is null)
            return arguments;
        var current = CaptureLocals();
        try
        {
            RestoreLocals(callSite.Locals);
            return names.Select(ResolveLocal).ToArray();
        }
        finally
        {
            RestoreLocals(current);
        }
    }

    private void EmitUserStreamStage(RuntimeValue value, RuntimeUserStreamStage stage)
    {
        var returnLocals = CaptureLocals();
        var previousInvocation = _currentBlockInvocation;
        var previousFunction = _currentFunction;
        var previousFunctions = _currentFunctions;
        var previousContinuation = _currentStreamContinuation;
        var callerAsyncScopes = _asyncScopeSnapshots.ToArray();
        var preserveCaller = _activeAsyncCfg is not null;
        if (preserveCaller)
        {
            _asyncHiddenScopes.Push(new AsyncHiddenScope(returnLocals, callerAsyncScopes));
            _asyncScopeSnapshots.Clear();
            _asyncScopeSnapshots.Push(stage.StateLocals);
        }
        _streamProducerCallers.Push(returnLocals);
        try
        {
            RestoreLocals(stage.StateLocals);
            var inputName = stage.Function.InputName ?? "it";
            _locals[inputName] = value;
            if (_streamResultTransfers.ContainsKey(value))
                _borrowedOwnedLocals.Add(inputName);
            if (stage.Function.BlockInputType is not null)
            {
                var additionalBlockParameters = stage.Function.AdditionalBlockParameters ?? [];
                var additionalItemNames = stage.Call.AdditionalItemNames ?? [];
                if (additionalItemNames.Count != additionalBlockParameters.Count)
                {
                    throw new SollangException(
                        $"block function '{stage.Function.Name}' expects "
                        + $"{1 + additionalBlockParameters.Count} block item name(s)");
                }
                _currentBlockInvocation = new RuntimeBlockInvocation(
                    stage.Call.ItemName,
                    additionalItemNames.Select((name, index) =>
                        (name, additionalBlockParameters[index].Type)).ToArray(),
                    stage.Call.Body,
                    stage.CallSite.Locals,
                    stage.CallSite.Functions,
                    stage.CallSite.Function,
                    stage.Function.BlockResultType ?? BoundType.Unit,
                    OwnsItem: false,
                    CallerAsyncScopes: stage.CallSite.AsyncScopes,
                    LoopAuthority: stage.CallSite.LoopAuthority);
            }
            _currentFunction = stage.Function;
            _currentFunctions = CreateFunctionScope(stage.CallSite.Functions, stage.Function.LocalFunctions);
            _currentStreamContinuation = stage.Next;
            EmitStatements(stage.Function.BlockBody
                .Where(static statement => statement is not BindingStatement { IsStreamState: true })
                .ToArray());
            if (!_currentBlockTerminated && stage.Function.Body is not null)
            {
                var result = EmitExpression(stage.Function.Body);
                EnsureRuntimeType(result, stage.Function.ReturnType, stage.Function.Name);
            }
        }
        finally
        {
            _streamProducerCallers.Pop();
            if (preserveCaller)
            {
                _asyncHiddenScopes.Pop();
                _asyncScopeSnapshots.Clear();
                foreach (var scope in callerAsyncScopes.Reverse())
                    _asyncScopeSnapshots.Push(scope);
            }
            _currentBlockInvocation = previousInvocation;
            _currentFunction = previousFunction;
            _currentFunctions = previousFunctions;
            _currentStreamContinuation = previousContinuation;
            RestoreLocals(returnLocals);
        }
    }

    private LocalScope CaptureLocals()
    {
        return new LocalScope(
            new Dictionary<string, RuntimeValue>(_locals, StringComparer.Ordinal),
            new HashSet<string>(_mutableLocals, StringComparer.Ordinal),
            new HashSet<string>(_borrowedMutableLocals, StringComparer.Ordinal),
            new HashSet<string>(_borrowedOwnedLocals, StringComparer.Ordinal),
            _movedOwnedStructFields.ToDictionary(
                static item => item.Key,
                static item => new HashSet<string>(item.Value, StringComparer.Ordinal),
                StringComparer.Ordinal),
            new Dictionary<string, MutableContainerSlot>(_mutableContainerSlots, StringComparer.Ordinal),
            new Dictionary<string, string>(_mutableStructSlots, StringComparer.Ordinal),
            new Dictionary<string, string>(_mutableScalarSlots, StringComparer.Ordinal),
            new Dictionary<string, string>(_readonlyCaptureBorrowPointers, StringComparer.Ordinal),
            new Dictionary<RuntimeValue, string>(_readonlyValueSlots, ReferenceEqualityComparer.Instance),
            new Dictionary<string, string>(_borrowedOwnedTransferFlags, StringComparer.Ordinal),
            [.. _terminatingOwnedCleanupObligations]);
    }

    private void ClearLocalState()
    {
        _currentHoistedAllocas = null;
        _releasedOwnerFlag = null;
        _currentAsyncDiagnosticHeader = "null";
        _locals.Clear();
        _mutableLocals.Clear();
        _borrowedMutableLocals.Clear();
        _borrowedOwnedLocals.Clear();
        _terminatingOwnedCleanupObligations.Clear();
        _nextOwnedCleanupBindingId = 0;
        _movedOwnedStructFields.Clear();
        _mutableContainerSlots.Clear();
        _mutableStructSlots.Clear();
        _mutableScalarSlots.Clear();
        _readonlyCaptureBorrowPointers.Clear();
        _readonlyValueSlots.Clear();
    }

    private void SelectStackFrame(BoundFunction function)
    {
        _currentStackFramePlan = _program.FunctionStackFrames.TryGetValue(function, out var frame)
            ? frame
            : StackFramePlan.Empty;
    }

    private void EmitStackFrameAllocations()
    {
        foreach (var slot in _currentStackFramePlan.Slots)
        {
            EmitAlloca(
                StackSlotPointer(slot.Index),
                $"[{slot.Size.ToString(CultureInfo.InvariantCulture)} x i8]",
                slot.Alignment);
        }
        _currentHoistedAllocas = _activeFunctions.CreateInsertionPoint();
    }

    private string EmitStackLifetimeStart(object unit)
    {
        if (!_currentStackFramePlan.TryGetAllocation(unit, out var allocation))
        {
            throw new SollangException("stack-promoted container has no frame allocation");
        }

        var pointer = StackSlotPointer(allocation.SlotIndex);
        EmitInstruction(
            $"call void @llvm.lifetime.start.p0(i64 {allocation.Size.ToString(CultureInfo.InvariantCulture)}, ptr {pointer})");
        return pointer;
    }

    private void EmitStackLifetimeEndsAfter(object unit)
    {
        // Lifetime intrinsics are ordinary LLVM instructions and therefore
        // cannot be appended after ret, br, unreachable, or another terminator.
        // Omitting the hint on a terminating path is semantically harmless;
        // emitting it would make every following label part of invalid IR.
        if (_currentBlockTerminated)
        {
            return;
        }
        foreach (var allocation in _currentStackFramePlan.GetLifetimesEndingAfter(unit))
        {
            EmitStackLifetimeEnd(allocation);
        }
    }

    private void EmitStackLifetimeEnd(StackAllocationPlan allocation)
    {
        EmitInstruction(
            $"call void @llvm.lifetime.end.p0(i64 {allocation.Size.ToString(CultureInfo.InvariantCulture)}, ptr {StackSlotPointer(allocation.SlotIndex)})");
    }

    private static string StackSlotPointer(int slotIndex)
    {
        return $"%stack_slot{slotIndex.ToString(CultureInfo.InvariantCulture)}";
    }

    private void RestoreLocals(LocalScope scope)
    {
        _locals.Clear();
        foreach (var (name, value) in scope.Locals)
        {
            _locals.Add(name, value);
        }

        _mutableLocals.Clear();
        foreach (var name in scope.MutableLocals)
        {
            _mutableLocals.Add(name);
        }

        _borrowedMutableLocals.Clear();
        foreach (var name in scope.BorrowedMutableLocals)
        {
            _borrowedMutableLocals.Add(name);
        }

        _borrowedOwnedLocals.Clear();
        foreach (var name in scope.BorrowedOwnedLocals)
        {
            _borrowedOwnedLocals.Add(name);
        }

        _borrowedOwnedTransferFlags.Clear();
        foreach (var (name, pointer) in scope.BorrowedOwnedTransferFlags)
        {
            _borrowedOwnedTransferFlags.Add(name, pointer);
        }

        _movedOwnedStructFields.Clear();
        foreach (var (name, fields) in scope.MovedOwnedStructFields)
        {
            _movedOwnedStructFields.Add(
                name,
                new HashSet<string>(fields, StringComparer.Ordinal));
        }

        _mutableContainerSlots.Clear();
        foreach (var (name, slot) in scope.MutableContainerSlots)
        {
            _mutableContainerSlots.Add(name, slot);
        }

        _mutableStructSlots.Clear();
        foreach (var (name, pointer) in scope.MutableStructSlots)
        {
            _mutableStructSlots.Add(name, pointer);
        }

        _mutableScalarSlots.Clear();
        foreach (var (name, pointer) in scope.MutableScalarSlots)
        {
            _mutableScalarSlots.Add(name, pointer);
        }

        _readonlyCaptureBorrowPointers.Clear();
        foreach (var (name, pointer) in scope.ReadonlyCaptureBorrowPointers)
        {
            _readonlyCaptureBorrowPointers.Add(name, pointer);
        }

        _readonlyValueSlots.Clear();
        foreach (var (value, pointer) in scope.ReadonlyValueSlots)
        {
            _readonlyValueSlots.Add(value, pointer);
        }

        _terminatingOwnedCleanupObligations.Clear();
        _terminatingOwnedCleanupObligations.AddRange(scope.TerminatingOwnedCleanupObligations);
    }

    private static LocalScope KeepLocalsInScope(LocalScope scope, IEnumerable<string> names)
    {
        var retainedNames = names.ToHashSet(StringComparer.Ordinal);
        var retainedLocals = scope.Locals
            .Where(local => retainedNames.Contains(local.Key))
            .ToDictionary(static local => local.Key, static local => local.Value, StringComparer.Ordinal);
        var retainedValues = retainedLocals.Values.ToHashSet<RuntimeValue>(ReferenceEqualityComparer.Instance);
        return new LocalScope(
            retainedLocals,
            scope.MutableLocals.Where(retainedNames.Contains).ToHashSet(StringComparer.Ordinal),
            scope.BorrowedMutableLocals.Where(retainedNames.Contains).ToHashSet(StringComparer.Ordinal),
            scope.BorrowedOwnedLocals.Where(retainedNames.Contains).ToHashSet(StringComparer.Ordinal),
            scope.MovedOwnedStructFields
                .Where(item => retainedNames.Contains(item.Key))
                .ToDictionary(
                    static item => item.Key,
                    static item => new HashSet<string>(item.Value, StringComparer.Ordinal),
                    StringComparer.Ordinal),
            scope.MutableContainerSlots
                .Where(slot => retainedNames.Contains(slot.Key))
                .ToDictionary(static slot => slot.Key, static slot => slot.Value, StringComparer.Ordinal),
            scope.MutableStructSlots
                .Where(slot => retainedNames.Contains(slot.Key))
                .ToDictionary(static slot => slot.Key, static slot => slot.Value, StringComparer.Ordinal),
            scope.MutableScalarSlots
                .Where(slot => retainedNames.Contains(slot.Key))
                .ToDictionary(static slot => slot.Key, static slot => slot.Value, StringComparer.Ordinal),
            scope.ReadonlyCaptureBorrowPointers
                .Where(pointer => retainedNames.Contains(pointer.Key))
                .ToDictionary(static pointer => pointer.Key, static pointer => pointer.Value, StringComparer.Ordinal),
            scope.ReadonlyValueSlots
                .Where(slot => retainedValues.Contains(slot.Key))
                .ToDictionary(static slot => slot.Key, static slot => slot.Value, scope.ReadonlyValueSlots.Comparer),
            scope.BorrowedOwnedTransferFlags
                .Where(flag => retainedNames.Contains(flag.Key))
                .ToDictionary(static flag => flag.Key, static flag => flag.Value, StringComparer.Ordinal),
            scope.TerminatingOwnedCleanupObligations
                .Where(obligation => obligation.BindingName is null
                    || retainedNames.Contains(obligation.BindingName))
                .ToList());
    }

    private static void RestoreAsyncShadowedBinding(
        LocalScope target, LocalScope protectedBinding, string name, string? sourceName = null)
    {
        sourceName ??= name;
        static void CopySet(HashSet<string> targetSet, HashSet<string> sourceSet, string key, string sourceKey)
        {
            if (sourceSet.Contains(sourceKey)) targetSet.Add(key);
            else targetSet.Remove(key);
        }
        static void CopyMap<T>(Dictionary<string, T> targetMap, Dictionary<string, T> sourceMap, string key, string sourceKey)
        {
            if (sourceMap.TryGetValue(sourceKey, out var value)) targetMap[key] = value;
            else targetMap.Remove(key);
        }
        CopyMap(target.Locals, protectedBinding.Locals, name, sourceName);
        CopySet(target.MutableLocals, protectedBinding.MutableLocals, name, sourceName);
        CopySet(target.BorrowedMutableLocals, protectedBinding.BorrowedMutableLocals, name, sourceName);
        CopySet(target.BorrowedOwnedLocals, protectedBinding.BorrowedOwnedLocals, name, sourceName);
        CopyMap(target.MutableScalarSlots, protectedBinding.MutableScalarSlots, name, sourceName);
        CopyMap(target.MutableStructSlots, protectedBinding.MutableStructSlots, name, sourceName);
        CopyMap(target.MutableContainerSlots, protectedBinding.MutableContainerSlots, name, sourceName);
        CopyMap(target.ReadonlyCaptureBorrowPointers, protectedBinding.ReadonlyCaptureBorrowPointers, name, sourceName);
        CopyMap(target.BorrowedOwnedTransferFlags, protectedBinding.BorrowedOwnedTransferFlags, name, sourceName);
        if (protectedBinding.MovedOwnedStructFields.TryGetValue(sourceName, out var fields))
            target.MovedOwnedStructFields[name] = new HashSet<string>(fields, StringComparer.Ordinal);
        else
            target.MovedOwnedStructFields.Remove(name);
        foreach (var (value, pointer) in protectedBinding.ReadonlyValueSlots)
            target.ReadonlyValueSlots[value] = pointer;
        target.TerminatingOwnedCleanupObligations.RemoveAll(obligation => obligation.BindingName == name);
        target.TerminatingOwnedCleanupObligations.AddRange(protectedBinding.TerminatingOwnedCleanupObligations
            .Where(obligation => obligation.BindingName == sourceName)
            .Select(obligation => obligation with { BindingName = name }));
    }

    private void DropOwnedLocals(
        string? transferredOwnerName = null,
        Expression? transferredExpression = null)
    {
        foreach (var (name, storedValue) in _locals.Reverse())
        {
            // Match payload locals are views. Their obligations below own
            // cleanup, including the siblings of a projected return value.
            if (_borrowedOwnedLocals.Contains(name))
                continue;
            if (string.Equals(name, transferredOwnerName, StringComparison.Ordinal))
            {
                if (TryDropTransferredOwnerSiblings(name, storedValue, transferredExpression))
                {
                    continue;
                }
                EndMutableContainerSlotLifetime(name);
                continue;
            }
            DropOwnedLocal(name, storedValue);
        }
        foreach (var obligation in _terminatingOwnedCleanupObligations.AsEnumerable().Reverse())
        {
            DropTerminatingOwnedCleanupObligation(obligation);
        }
    }

    private void DropOwnedLocalsCreatedSince(
        LocalScope outerScope,
        string? transferredOwnerName,
        Expression? transferredExpression = null,
        List<(LocalScope Scope, string Name)>? droppedBindings = null)
    {
        var cleanupScope = droppedBindings is null ? null : CaptureLocals();
        foreach (var (name, storedValue) in _locals.Reverse())
        {
            if (outerScope.Locals.ContainsKey(name))
            {
                continue;
            }

            if (string.Equals(name, transferredOwnerName, StringComparison.Ordinal))
            {
                if (TryDropTransferredOwnerSiblings(name, storedValue, transferredExpression))
                {
                    continue;
                }
                EndMutableContainerSlotLifetime(name);
                continue;
            }

            DropOwnedLocal(name, storedValue);
            if (cleanupScope is not null
                && !cleanupScope.BorrowedMutableLocals.Contains(name)
                && !cleanupScope.BorrowedOwnedLocals.Contains(name))
                droppedBindings!.Add((cleanupScope, name));
        }
    }

    private bool TryDropTransferredOwnerSiblings(
        string ownerName,
        RuntimeValue storedValue,
        Expression? transferredExpression)
    {
        if (transferredExpression is null
            || !_program.Types.IsStruct(storedValue.Type)
            || GetTransferredOwnedStructFieldPaths(
                transferredExpression,
                ownerName,
                storedValue.Type) is not { } transferredFieldPaths)
        {
            return false;
        }

        var owner = _mutableStructSlots.TryGetValue(ownerName, out var structPointer)
            ? LoadMutableStruct(storedValue, structPointer)
            : storedValue;
        DropOwnedStructFieldsExceptMoved(
            ownerName,
            (RuntimeStruct)owner,
            [.. transferredFieldPaths]);
        EndMutableContainerSlotLifetime(ownerName);
        return true;
    }

    private void DropOwnedLocal(string name, RuntimeValue storedValue)
    {
        if (_borrowedMutableLocals.Contains(name) || _borrowedOwnedLocals.Contains(name))
        {
            return;
        }

        var value = _mutableStructSlots.TryGetValue(name, out var structPointer)
            ? LoadMutableStruct(storedValue, structPointer)
            : LoadMutableContainer(name, storedValue);
        if (value is RuntimeStruct structure
            && _movedOwnedStructFields.ContainsKey(name))
        {
            DropOwnedStructFieldsExceptMoved(name, structure);
        }
        else
        {
            DropOwnedRuntimeValue(value);
        }
        EndMutableContainerSlotLifetime(name);
    }

    private void DropTerminatingOwnedCleanupObligation(TerminatingOwnedCleanupObligation obligation)
    {
        if (obligation.ExcludedProjectedPath is { } excludedPath
            && obligation.Value is RuntimeStruct projectedOwner)
        {
            DropOwnedStructFieldsExceptTransferred(
                projectedOwner,
                [excludedPath.Split('.')]);
            return;
        }
        // Early return/break/continue must honor the same projected transfers
        // as an arm's ordinary exit. The payload's retained flag alone only
        // distinguishes a whole move; sibling fields still need cleanup.
        if (obligation.BindingName is { } bindingName
            && obligation.Value is RuntimeStruct payload
            && _movedOwnedStructFields.TryGetValue(bindingName, out var movedFields)
            && movedFields.Count > 0)
        {
            var transferredPaths = movedFields.Select(static path =>
                (IReadOnlyList<string>)path.Split('.')).ToArray();
            if (obligation.RetainedFlag is { } payloadRetainedFlag)
                DropOwnedStructFieldsExceptTransferredIfRetained(payloadRetainedFlag, payload, transferredPaths);
            else
                DropOwnedStructFieldsExceptTransferred(payload, transferredPaths);
            return;
        }
        if (obligation.RetainedFlag is { } retainedFlag)
        {
            DropOwnedRuntimeValueIfRetained(retainedFlag, obligation.Value);
            return;
        }
        DropOwnedRuntimeValue(obligation.Value);
    }

    private RuntimeValue LoadMutableStruct(RuntimeValue storedValue, string pointer)
    {
        var loaded = NextTemp("mutable_struct");
        EmitLoad(loaded, LlvmStructType(storedValue.Type), pointer, 8);
        return new RuntimeStruct(storedValue.Type, loaded);
    }

    private void DropOwnedRuntimeValue(RuntimeValue value)
    {
        // The frame plan admits a local record only when its sole owned field
        // uses frame storage. No field of this instance needs a heap drop.
        if (value is RuntimeStruct { HasStackField: true })
        {
            return;
        }

        if (IsCustomOwnedType(value.Type)
            && value is not (RuntimeStaticIntArray or RuntimeStaticTextArray or RuntimeStaticInlineArray or RuntimeSourceText))
        {
            var materialized = MaterializeAggregateValue(value);
            EmitOwnedDropCall(value.Type, materialized.ValueName);
            return;
        }

        switch (value)
        {
            case RuntimeProducerStream stream:
                EmitProducerStreamLifecycle(stream, destroy: true);
                break;
            case RuntimeTask task:
                EmitAwaitTask(task, discardResult: true);
                break;
            case RuntimeStaticIntArray { Storage: RuntimeContainerStorage.Heap } array:
                EmitCall(target: null, "void", "sollang_free", $"ptr {array.PointerName}");
                break;
            case RuntimeStaticTextArray { Storage: RuntimeContainerStorage.Heap } array:
                EmitCall(target: null, "void", "sollang_free", $"ptr {array.PointerName}");
                break;
            case RuntimeStaticInlineArray { Storage: RuntimeContainerStorage.Heap } array:
                DropStaticInlineArrayElements(array);
                EmitCall(target: null, "void", "sollang_free", $"ptr {array.PointerName}");
                break;
            case RuntimeDynamicIntArray { Storage: RuntimeContainerStorage.Heap } array:
                EmitCall(target: null, "void", "sollang_free", $"ptr {array.PointerName}");
                break;
            case RuntimeDynamicInlineArray { Storage: RuntimeContainerStorage.Heap } array:
                DropDynamicInlineArrayElements(array);
                EmitCall(target: null, "void", "sollang_free", $"ptr {array.PointerName}");
                break;
            case RuntimeIntDictionary { Storage: RuntimeContainerStorage.Heap } dictionary:
                EmitCall(target: null, "void", "sollang_free", $"ptr {dictionary.PointerName}");
                break;
            case RuntimeInlineDictionary { Storage: RuntimeContainerStorage.Heap } dictionary:
                DropInlineDictionaryElements(dictionary);
                EmitCall(target: null, "void", "sollang_free", $"ptr {dictionary.PointerName}");
                break;
            case RuntimeArena arena:
                EmitCall(target: null, "void", "sollang_free", $"ptr {arena.PointerName}");
                break;
            case RuntimeMappedBytes mapped:
                EmitCall(target: null, "void", "sollang_mapped_unmap",
                    $"ptr {mapped.BasePointerName}, i64 {mapped.MappedLengthName}");
                break;
            case RuntimeSourceText source:
                EmitSourceTextUnmap(source.BasePointerName, source.MappedLengthName);
                break;
        }

    }

    // Producers keep the three-word handle, but their lifecycle callback
    // separates cancellation from reclamation. A join must retire its borrowers
    // before it finally destroys the input handles.
    private void EmitProducerStreamLifecycle(RuntimeProducerStream stream, bool destroy)
    {
        var hasDrop = NextTemp("stream_has_drop");
        EmitCompare(hasDrop, "ne", "ptr", stream.DropName, "null");
        var dropLabel = NextLabel("stream_drop");
        var doneLabel = NextLabel("stream_drop_done");
        EmitConditionalBranch(hasDrop, dropLabel, doneLabel);
        EmitFunctionLine();
        EmitLabel(dropLabel);
        var arguments = $"ptr {stream.ContextName}, i1 {(destroy ? "true" : "false")}";
        EmitIndirectCall(target: null, "void", stream.DropName, arguments);
        EmitBranch(doneLabel);
        EmitFunctionLine();
        EmitLabel(doneLabel);
        _currentBlockLabel = doneLabel;
    }

    private void DropStaticInlineArrayElements(RuntimeStaticInlineArray array)
    {
        var definition = _program.Types.GetStaticArray(array.ArrayType);
        if (!_program.Types.ContainsOwnedStorage(definition.ElementType))
        {
            return;
        }

        var llvmType = LlvmType(definition.ElementType);
        for (var index = 0; index < array.Length; index++)
        {
            var slot = NextTemp("drop_array_slot");
            EmitAssign(
                slot,
                $"getelementptr {llvmType}, ptr {array.PointerName}, i64 {index.ToString(System.Globalization.CultureInfo.InvariantCulture)}");
            var value = NextTemp("drop_array_value");
            EmitLoad(value, llvmType, slot, definition.ElementAlignment);
            EmitOwnedDropCall(definition.ElementType, value);
        }
    }

    private void DropDynamicInlineArrayElements(RuntimeDynamicInlineArray array)
    {
        var elementType = _program.Types.IsBoundedArray(array.ArrayType)
            ? _program.Types.GetBoundedArray(array.ArrayType).ElementType
            : _program.Types.GetDynamicArray(array.ArrayType).ElementType;
        var elementAlignment = _program.Types.IsBoundedArray(array.ArrayType)
            ? _program.Types.GetBoundedArray(array.ArrayType).ElementAlignment
            : _program.Types.GetDynamicArray(array.ArrayType).ElementAlignment;
        if (!_program.Types.ContainsOwnedStorage(elementType))
        {
            return;
        }

        var entryLabel = _currentBlockLabel;
        var loopLabel = NextLabel("drop_dynamic_array");
        var bodyLabel = NextLabel("drop_dynamic_array_body");
        var continueLabel = NextLabel("drop_dynamic_array_continue");
        var doneLabel = NextLabel("drop_dynamic_array_done");
        var nextIndex = NextTemp("drop_dynamic_array_next");
        var llvmType = LlvmType(elementType);
        EmitBranch(loopLabel);
        EmitFunctionLine();
        EmitLabel(loopLabel);
        var index = NextTemp("drop_dynamic_array_index");
        EmitPhi(index, "i64", ("0", entryLabel), (nextIndex, continueLabel));
        var active = NextTemp("drop_dynamic_array_active");
        EmitCompare(active, "ult", "i64", index, array.LengthName);
        EmitConditionalBranch(active, bodyLabel, doneLabel);
        EmitFunctionLine();
        EmitLabel(bodyLabel);
        string slot;
        if (_program.Types.IsDeque(array.ArrayType))
        {
            slot = EmitDequeElementPointer(array, index, "drop_deque");
        }
        else
        {
            slot = NextTemp("drop_dynamic_array_slot");
            EmitAssign(slot, $"getelementptr {llvmType}, ptr {array.PointerName}, i64 {index}");
        }
        var value = NextTemp("drop_dynamic_array_value");
        EmitLoad(value, llvmType, slot, elementAlignment);
        EmitOwnedDropCall(elementType, value);
        EmitBranch(continueLabel);
        EmitFunctionLine();
        EmitLabel(continueLabel);
        _currentBlockLabel = continueLabel;
        EmitBinary(nextIndex, "add", "i64", index, "1");
        EmitBranch(loopLabel);
        EmitFunctionLine();
        EmitLabel(doneLabel);
        _currentBlockLabel = doneLabel;
    }

    private static bool RequiresHeapAllocation(RuntimeValue value)
    {
        return value is RuntimeStaticIntArray { Storage: RuntimeContainerStorage.Heap }
            or RuntimeStaticTextArray { Storage: RuntimeContainerStorage.Heap }
            or RuntimeStaticInlineArray { Storage: RuntimeContainerStorage.Heap }
            or RuntimeDynamicIntArray { Storage: RuntimeContainerStorage.Heap }
            or RuntimeDynamicInlineArray { Storage: RuntimeContainerStorage.Heap }
            or RuntimeIntDictionary { Storage: RuntimeContainerStorage.Heap }
            or RuntimeInlineDictionary { Storage: RuntimeContainerStorage.Heap }
            or RuntimeArena
            or RuntimeBox
            or RuntimeTask
            or RuntimeProducerStream;
    }

    private bool IsOwnedContainerRuntimeValue(RuntimeValue value)
    {
        return value is RuntimeDynamicIntArray or RuntimeDynamicInlineArray or RuntimeIntDictionary or RuntimeInlineDictionary
            || _program.Types.ContainsOwnedStorage(value.Type);
    }

    private void RemoveLocal(string name)
    {
        if (_borrowedOwnedTransferFlags.TryGetValue(name, out var transferFlag))
        {
            EmitStore("i1", "false", transferFlag, 1);
        }
        EndMutableContainerSlotLifetime(name);
        _locals.Remove(name);
        _mutableLocals.Remove(name);
        _borrowedMutableLocals.Remove(name);
        _borrowedOwnedLocals.Remove(name);
        _movedOwnedStructFields.Remove(name);
        _mutableContainerSlots.Remove(name);
        _mutableStructSlots.Remove(name);
        _mutableScalarSlots.Remove(name);
    }

    private void MarkMovedOwnedStructField(string ownerName, string fieldName)
    {
        if (_locals.TryGetValue(ownerName, out var ownerValue)
            && ownerValue is RuntimeStruct owner)
        {
            var movedPaths = _movedOwnedStructFields.TryGetValue(ownerName, out var existingFields)
                ? existingFields
                    .Append(fieldName)
                    .Select(static path => (IReadOnlyList<string>)path.Split('.'))
                    .ToArray()
                : [(IReadOnlyList<string>)fieldName.Split('.')];
            if (OwnedProjectionPathsCoverStorage(owner.Type, movedPaths))
            {
                if (_borrowedOwnedTransferFlags.TryGetValue(ownerName, out var transferFlag))
                {
                    EmitStore("i1", "false", transferFlag, 1);
                }
            }
        }
        if (!_movedOwnedStructFields.TryGetValue(ownerName, out var fields))
        {
            fields = new HashSet<string>(StringComparer.Ordinal);
            _movedOwnedStructFields.Add(ownerName, fields);
        }
        fields.Add(fieldName);
    }

    private bool IsMovedOwnedStructField(string ownerName, string fieldName) =>
        _movedOwnedStructFields.TryGetValue(ownerName, out var fields)
        && fields.Contains(fieldName);

    private bool IsMovedOwnedStructPath(string ownerName, IReadOnlyList<string> fieldPath, bool allowMovedDescendant)
    {
        if (!_movedOwnedStructFields.TryGetValue(ownerName, out var movedPaths))
        {
            return false;
        }
        return movedPaths.Any(path =>
        {
            var moved = path.Split('.');
            var common = Math.Min(moved.Length, fieldPath.Count);
            if (!moved.Take(common).SequenceEqual(fieldPath.Take(common), StringComparer.Ordinal))
            {
                return false;
            }
            return moved.Length <= fieldPath.Count || !allowMovedDescendant;
        });
    }

    private void RepairMovedOwnedStructField(string ownerName, string fieldName)
    {
        if (!_movedOwnedStructFields.TryGetValue(ownerName, out var fields))
        {
            return;
        }
        fields.Remove(fieldName);
        if (fields.Count == 0)
        {
            _movedOwnedStructFields.Remove(ownerName);
        }
    }

    private void DropOwnedStructFieldsExceptMoved(
        string ownerName,
        RuntimeStruct owner,
        params string[] additionallyExcludedFieldPaths)
    {
        var transferredPaths = _movedOwnedStructFields.TryGetValue(ownerName, out var movedFields)
            ? movedFields.Select(static path => (IReadOnlyList<string>)path.Split('.')).ToList()
            : [];
        transferredPaths.AddRange(additionallyExcludedFieldPaths.Select(static path =>
            (IReadOnlyList<string>)path.Split('.')));
        DropOwnedStructFieldsExceptTransferred(owner, transferredPaths);
    }

    private void DropOwnedStructFieldsExceptMovedAndTransferred(
        string ownerName,
        RuntimeStruct owner,
        IReadOnlyList<IReadOnlyList<string>> transferredPaths)
    {
        var combinedPaths = _movedOwnedStructFields.TryGetValue(ownerName, out var movedFields)
            ? movedFields.Select(static path => (IReadOnlyList<string>)path.Split('.')).ToList()
            : [];
        combinedPaths.AddRange(transferredPaths);
        DropOwnedStructFieldsExceptTransferred(owner, combinedPaths);
    }

    private void DropOwnedStructFieldsExceptTransferred(
        RuntimeStruct owner,
        IReadOnlyList<IReadOnlyList<string>> transferredPaths,
        IReadOnlySet<string>? excludedFieldNames = null)
    {
        var definition = _program.Types.GetStruct(owner.Type);
        var llvmType = LlvmStructType(owner.Type);
        foreach (var field in definition.Fields.Where(field =>
                     (excludedFieldNames is null || !excludedFieldNames.Contains(field.Name))
                     && _program.Types.ContainsOwnedStorage(field.Type)))
        {
            var matchingPaths = transferredPaths
                .Where(path => path.Count > 0 && string.Equals(path[0], field.Name, StringComparison.Ordinal))
                .ToArray();
            if (matchingPaths.Any(path => path.Count == 1))
            {
                continue;
            }

            var value = NextTemp("drop_untransferred_field");
            EmitAssign(
                value,
                $"extractvalue {llvmType} {owner.ValueName}, {field.Index.ToString(CultureInfo.InvariantCulture)}");
            if (matchingPaths.Length == 0)
            {
                EmitOwnedDropCall(field.Type, value);
                continue;
            }
            if (!_program.Types.IsStruct(field.Type))
            {
                throw new SollangException(
                    $"owned projection transfer path descends through non-struct field '{definition.Name}.{field.Name}'");
            }

            var nestedPaths = matchingPaths
                .Select(path => (IReadOnlyList<string>)path.Skip(1).ToArray())
                .ToArray();
            DropOwnedStructFieldsExceptTransferred(
                new RuntimeStruct(field.Type, value),
                nestedPaths);
        }
    }

    private void CreateMutableContainerSlot(BindingStatement binding, RuntimeValue value)
    {
        var isInlineBoundedContainer = value switch
        {
            RuntimeDynamicInlineArray array => _program.Types.IsBoundedArray(array.ArrayType),
            RuntimeInlineDictionary dictionary => _program.Types.IsBoundedDictionary(dictionary.DictionaryType),
            _ => false
        };
        if (!RequiresHeapAllocation(value) && !isInlineBoundedContainer)
        {
            // Copyable enums are mutable values too. Keeping only their initial
            // SSA value loses rebindings when branch/loop scopes are restored.
            // Owned enums retain their separate transfer/drop policy.
            var isCopyableEnum = value is RuntimeEnum
                && !_program.Types.ContainsOwnedStorage(value.Type);
            if (value is not (RuntimeInt or RuntimeFloat or RuntimeBool or RuntimeText)
                && !isCopyableEnum)
            {
                return;
            }
            var materialized = MaterializeAggregateValue(value);
            var scalarPointer = NextTemp("mutable_scalar_slot");
            EmitAlloca(scalarPointer, materialized.TypeName, RuntimeAlignment(value.Type));
            EmitStore(materialized.TypeName, materialized.ValueName, scalarPointer, RuntimeAlignment(value.Type));
            _mutableScalarSlots.Add(binding.Name, scalarPointer);
            return;
        }

        MutableContainerSlot slot;
        if (_currentStackFramePlan.TryGetAllocation(binding, out var allocation))
        {
            var pointerAddress = EmitStackLifetimeStart(binding);
            var lengthAddress = NextTemp("mutable_len_addr");
            EmitAssign(lengthAddress, $"getelementptr i8, ptr {pointerAddress}, i64 8");
            var capacityAddress = NextTemp("mutable_capacity_addr");
            EmitAssign(capacityAddress, $"getelementptr i8, ptr {pointerAddress}, i64 16");
            slot = new MutableContainerSlot(
                pointerAddress,
                lengthAddress,
                capacityAddress,
                allocation);
        }
        else
        {
            slot = new MutableContainerSlot(
                NextTemp("mutable_ptr_addr"),
                NextTemp("mutable_len_addr"),
                NextTemp("mutable_capacity_addr"),
                StackAllocation: null);
            EmitAlloca(slot.PointerAddress, "ptr", 8);
            EmitAlloca(slot.LengthAddress, "i64", 8);
            EmitAlloca(slot.CapacityAddress, "i64", 8);
        }

        _mutableContainerSlots[binding.Name] = slot;
        StoreMutableContainer(binding.Name, value);
    }

    private void EndMutableContainerSlotLifetime(string name)
    {
        if (_mutableContainerSlots.TryGetValue(name, out var slot)
            && slot.StackAllocation is not null)
        {
            EmitStackLifetimeEnd(slot.StackAllocation);
        }
    }

    private RuntimeValue LoadMutableContainer(string name, RuntimeValue value)
    {
        if (!_mutableContainerSlots.TryGetValue(name, out var slot))
        {
            return value;
        }

        var pointer = NextTemp("mutable_ptr");
        var length = NextTemp("mutable_len");
        var capacity = NextTemp("mutable_capacity");
        EmitLoad(pointer, "ptr", slot.PointerAddress, 8);
        EmitLoad(length, "i64", slot.LengthAddress, 8);
        EmitLoad(capacity, "i64", slot.CapacityAddress, 8);

        return value switch
        {
            RuntimeStaticIntArray array => array with { PointerName = pointer, LengthName = length },
            RuntimeStaticTextArray array => array with { PointerName = pointer, LengthName = length },
            RuntimeStaticInlineArray array => array with { PointerName = pointer, LengthName = length },
            RuntimeDynamicIntArray => new RuntimeDynamicIntArray(pointer, length, capacity),
            RuntimeDynamicInlineArray array => array with
            {
                PointerName = pointer,
                LengthName = length,
                CapacityName = capacity
            },
            RuntimeIntDictionary => new RuntimeIntDictionary(pointer, length, capacity),
            RuntimeArena => new RuntimeArena(pointer, length, capacity),
            RuntimeInlineDictionary dictionary => dictionary with
            {
                PointerName = pointer,
                LengthName = length,
                CapacityName = capacity
            },
            _ => value
        };
    }

    private void StoreMutableContainer(string name, RuntimeValue value)
    {
        if (!_mutableContainerSlots.TryGetValue(name, out var slot))
        {
            return;
        }

        switch (value)
        {
            case RuntimeStaticIntArray array:
                EmitStore("ptr", array.PointerName, slot.PointerAddress, 8);
                EmitStore("i64", array.LengthName, slot.LengthAddress, 8);
                EmitStore("i64", array.AllocatedLength.ToString(CultureInfo.InvariantCulture), slot.CapacityAddress, 8);
                break;
            case RuntimeStaticTextArray array:
                EmitStore("ptr", array.PointerName, slot.PointerAddress, 8);
                EmitStore("i64", array.LengthName, slot.LengthAddress, 8);
                EmitStore("i64", array.AllocatedLength.ToString(CultureInfo.InvariantCulture), slot.CapacityAddress, 8);
                break;
            case RuntimeStaticInlineArray array:
                EmitStore("ptr", array.PointerName, slot.PointerAddress, 8);
                EmitStore("i64", array.LengthName, slot.LengthAddress, 8);
                EmitStore("i64", array.AllocatedLength.ToString(CultureInfo.InvariantCulture), slot.CapacityAddress, 8);
                break;
            case RuntimeDynamicIntArray array:
                EmitStore("ptr", array.PointerName, slot.PointerAddress, 8);
                EmitStore("i64", array.LengthName, slot.LengthAddress, 8);
                EmitStore("i64", array.CapacityName, slot.CapacityAddress, 8);
                break;
            case RuntimeDynamicInlineArray array:
                EmitStore("ptr", array.PointerName, slot.PointerAddress, 8);
                EmitStore("i64", array.LengthName, slot.LengthAddress, 8);
                EmitStore("i64", array.CapacityName, slot.CapacityAddress, 8);
                break;
            case RuntimeArena arena:
                EmitStore("ptr", arena.PointerName, slot.PointerAddress, 8);
                EmitStore("i64", arena.UsedName, slot.LengthAddress, 8);
                EmitStore("i64", arena.CapacityName, slot.CapacityAddress, 8);
                break;
            case RuntimeIntDictionary dictionary:
                EmitStore("ptr", dictionary.PointerName, slot.PointerAddress, 8);
                EmitStore("i64", dictionary.LengthName, slot.LengthAddress, 8);
                EmitStore("i64", dictionary.CapacityName, slot.CapacityAddress, 8);
                break;
            case RuntimeInlineDictionary dictionary:
                EmitStore("ptr", dictionary.PointerName, slot.PointerAddress, 8);
                EmitStore("i64", dictionary.LengthName, slot.LengthAddress, 8);
                EmitStore("i64", dictionary.CapacityName, slot.CapacityAddress, 8);
                break;
        }
    }

    private string? GetMoveConsumingContainerSourceName(Expression expression)
    {
        if (expression is EnumMatchExpression match)
        {
            return GetMoveConsumingContainerSourceName(match.Subject);
        }

        if (expression is not FlowExpression flow || flow.Targets.Count == 0)
        {
            return null;
        }

        // await/cancel consume the value entering that target. Only a first
        // target consumes this flow's source; a later target may consume a
        // Task produced from a borrowed property such as an array's length.
        var consumesSourceTask = flow.Targets[0].Path.Count == 1
            && flow.Targets[0].Path[0] is "await" or "cancel";
        if (consumesSourceTask
            && TryGetOwnedFieldProjection(flow.Source, out var projectedOwnerName, out _))
        {
            return projectedOwnerName;
        }

        if (flow.Source is not NameExpression name)
        {
            return GetMoveConsumingContainerSourceName(flow.Source);
        }

        if (consumesSourceTask)
        {
            return name.Name;
        }

        var lastTarget = flow.Targets[^1];
        if (_program.ResolvedGenericCalls.ContainsKey(lastTarget))
        {
            return null;
        }

        if (lastTarget.Path.Count != 1
            || lastTarget.Path[0] is not ("append" or "updated"))
        {
            return null;
        }

        return name.Name;
    }

    private bool IsAnonymousOwnedExpression(Expression expression)
    {
        return expression switch
        {
            NameExpression => false,
            FieldAccessExpression field => IsAnonymousOwnedExpression(field.Source),
            IndexExpression index => IsAnonymousOwnedExpression(index.Source),
            _ => true
        };
    }

    private IReadOnlyList<string> GetOwnedStructFieldSourceNames(Expression expression)
    {
        if (expression is not StructLiteralExpression literal
            || !_program.Types.TryResolve(literal.TypeName, out var type)
            || !_program.Types.IsStruct(type))
        {
            return [];
        }

        var definition = _program.Types.GetStruct(type);
        var transferred = new List<string>();
        foreach (var initializer in literal.Fields)
        {
            var field = definition.Fields.FirstOrDefault(candidate => candidate.Name == initializer.Name);
            if (field is not null
                && _program.Types.ContainsOwnedStorage(field.Type)
                && initializer.Value is NameExpression name
                && _locals.TryGetValue(name.Name, out var source)
                && source.Type == field.Type)
            {
                transferred.Add(name.Name);
            }
        }
        return transferred;
    }

    private string? GetBlockResultTransferredOwnerName(Expression expression)
    {
        if (expression is NameExpression name)
        {
            return name.Name;
        }

        var transferredLocalNames = _locals
            .Where(local => _program.Types.ContainsOwnedStorage(local.Value.Type)
                && TransfersOwnerName(
                    expression,
                    local.Key,
                    isResult: true,
                    ownerType: local.Value.Type))
            .Select(static local => local.Key)
            .Distinct(StringComparer.Ordinal)
            .Take(2)
            .ToArray();
        if (transferredLocalNames.Length == 1)
        {
            return transferredLocalNames[0];
        }

        var movedSourceName = GetMoveConsumingContainerSourceName(expression);
        if (movedSourceName is not null)
        {
            return movedSourceName;
        }

        if (expression is CallExpression call
            && TryResolveCalledFunction(call, out var callFunction)
            && FunctionConsumesOwnedHeapInput(callFunction)
            && call.Arguments.Count == 1
            && call.Arguments[0] is NameExpression argumentName)
        {
            return argumentName.Name;
        }

        if (expression is FlowExpression flow
            && flow.Source is NameExpression sourceName
            && FlowTransfersOwnerName(flow, sourceName.Name, _locals.GetValueOrDefault(sourceName.Name)?.Type))
        {
            return sourceName.Name;
        }

        if (expression is IfExpression conditional && conditional.Else is not null)
        {
            return CommonTransferredOwnerName(
                GetBlockTransferredOwnerName(conditional.Then),
                GetBlockTransferredOwnerName(conditional.Else));
        }

        if (expression is WhenExpression whenExpression)
        {
            var transferredName = GetBlockTransferredOwnerName(whenExpression.Else);
            foreach (var arm in whenExpression.Arms)
            {
                transferredName = CommonTransferredOwnerName(
                    transferredName,
                    GetBlockTransferredOwnerName(arm.Body));
                if (transferredName is null)
                {
                    return null;
                }
            }

            return transferredName;
        }

        return null;
    }

    // A result can move several owned fields out of one owner, for example
    // through a struct literal. Every moved path is excluded from the owner's
    // residual cleanup; the remaining owned fields are still dropped.
    private IReadOnlyList<string>? GetTransferredOwnedStructFieldPaths(
        Expression expression,
        string ownerName,
        BoundType ownerType)
    {
        if (TryGetOwnedFieldProjection(expression, out var fieldOwner, out var fieldPath)
            && string.Equals(fieldOwner, ownerName, StringComparison.Ordinal))
        {
            var projectedType = ownerType;
            foreach (var fieldName in fieldPath)
            {
                if (!_program.Types.IsStruct(projectedType)
                    || _program.Types.GetStruct(projectedType).Fields.FirstOrDefault(field =>
                        string.Equals(field.Name, fieldName, StringComparison.Ordinal)) is not { } field)
                {
                    return null;
                }
                projectedType = field.Type;
            }
            return _program.Types.ContainsOwnedStorage(projectedType)
                ? [string.Join('.', fieldPath)]
                : null;
        }

        if (expression is CallExpression enumConstructor
            && enumConstructor.Path.Count >= 2
            && _program.Types.TryResolve(
                string.Join('.', enumConstructor.Path.Take(enumConstructor.Path.Count - 1)),
                out var enumType)
            && _program.Types.IsEnum(enumType))
        {
            return UnionTransferredFieldPaths(enumConstructor.Arguments, ownerName, ownerType);
        }

        if (expression is StructLiteralExpression structure)
        {
            return UnionTransferredFieldPaths(
                structure.Fields.Select(static initializer => initializer.Value),
                ownerName,
                ownerType);
        }

        if (expression is IfExpression conditional && conditional.Else is not null)
        {
            var thenFields = conditional.Then.Value is { } thenValue
                ? GetTransferredOwnedStructFieldPaths(thenValue, ownerName, ownerType)
                : null;
            var elseFields = conditional.Else.Value is { } elseValue
                ? GetTransferredOwnedStructFieldPaths(elseValue, ownerName, ownerType)
                : null;
            return SameTransferredFieldPaths(thenFields, elseFields) ? thenFields : null;
        }

        if (expression is WhenExpression whenExpression)
        {
            var branches = whenExpression.Arms.Select(static arm => arm.Body)
                .Append(whenExpression.Else)
                .ToArray();
            if (branches.Any(static branch => branch.Value is null))
            {
                return null;
            }
            var fields = branches.Select(branch =>
                    GetTransferredOwnedStructFieldPaths(branch.Value!, ownerName, ownerType))
                .ToArray();
            return fields.All(field => SameTransferredFieldPaths(fields[0], field))
                ? fields[0]
                : null;
        }

        return null;
    }

    private IReadOnlyList<string>? UnionTransferredFieldPaths(
        IEnumerable<Expression> expressions,
        string ownerName,
        BoundType ownerType)
    {
        var paths = new List<string>();
        foreach (var expression in expressions)
        {
            if (GetTransferredOwnedStructFieldPaths(expression, ownerName, ownerType) is not { } transferred)
            {
                continue;
            }
            foreach (var path in transferred)
            {
                if (!paths.Contains(path, StringComparer.Ordinal))
                {
                    paths.Add(path);
                }
            }
        }
        return paths.Count > 0 ? paths : null;
    }

    private static bool SameTransferredFieldPaths(
        IReadOnlyList<string>? left,
        IReadOnlyList<string>? right) =>
        left is not null
        && right is not null
        && left.Count == right.Count
        && left.ToHashSet(StringComparer.Ordinal).SetEquals(right);

    private string? GetFunctionResultTransferredOwnerName(
        BoundFunction function,
        Expression expression)
    {
        if (FunctionConsumesOwnedHeapInput(function)
            && function.InputType == function.ReturnType)
        {
            var inputName = function.InputName ?? "it";
            if (TransfersOwnerName(expression, inputName, isResult: true))
            {
                return inputName;
            }
        }
        foreach (var parameter in function.AdditionalParameters ?? [])
        {
            if (parameter.Ownership == BoundFunctionInputOwnership.Move
                && parameter.Type == function.ReturnType
                && TransfersOwnerName(expression, parameter.Name, isResult: true))
            {
                return parameter.Name;
            }
        }

        return GetBlockResultTransferredOwnerName(expression);
    }

    private bool TransfersOwnerName(
        Expression expression,
        string ownerName,
        bool isResult,
        BoundType? ownerType = null,
        bool anyPath = false)
    {
        if (isResult && expression is NameExpression name && name.Name == ownerName)
        {
            return true;
        }

        if (isResult
            && expression is FieldAccessExpression
            && ownerType is { } knownOwnerType
            && GetTransferredOwnedStructFieldPaths(expression, ownerName, knownOwnerType) is not null)
        {
            return true;
        }

        if (string.Equals(
            GetMoveConsumingContainerSourceName(expression),
            ownerName,
            StringComparison.Ordinal))
        {
            return true;
        }

        if (isResult
            && expression is StructLiteralExpression structure
            && _program.Types.TryResolve(structure.TypeName, out var structureType)
            && _program.Types.IsStruct(structureType))
        {
            var definition = _program.Types.GetStruct(structureType);
            if (structure.Fields.Any(initializer =>
                definition.Fields.First(field => field.Name == initializer.Name) is { Type: var fieldType }
                && _program.Types.ContainsOwnedStorage(fieldType)
                && !CopiesFixedStorageField(initializer.Value, fieldType)
                && TransfersOwnerName(initializer.Value, ownerName, isResult: true, ownerType: ownerType, anyPath: anyPath)))
            {
                return true;
            }
        }

        if (isResult
            && expression is CallExpression enumConstructor
            && enumConstructor.Path.Count >= 2
            && TryResolveRuntimeTypeName(
                string.Join('.', enumConstructor.Path.Take(enumConstructor.Path.Count - 1)),
                out var enumType)
            && _program.Types.IsEnum(enumType)
            && _program.Types.GetEnum(enumType).Variants.FirstOrDefault(
                variant => variant.Name == enumConstructor.Path[^1])?.PayloadType is { } payloadType
            && _program.Types.ContainsOwnedStorage(payloadType)
            && enumConstructor.Arguments.Any(argument =>
                TransfersOwnerName(argument, ownerName, isResult: true, ownerType: ownerType, anyPath: anyPath)))
        {
            return true;
        }

        if (expression is CallExpression call
            && TryResolveCalledFunction(call, out var callFunction)
            && CallTransfersOwnerName(call, callFunction, ownerName))
        {
            return true;
        }

        if (expression is TryExpression attempt
            && TransfersOwnerName(
                attempt.Value,
                ownerName,
                isResult: false,
                ownerType: ownerType,
                anyPath: anyPath))
        {
            return true;
        }

        if (expression is FlowExpression flow
            && FlowTransfersOwnerName(flow, ownerName, ownerType, anyPath))
        {
            return true;
        }

        if (expression is EnumMatchExpression
            {
                Subject: NameExpression enumSubject
            } ownedEnumMatch
            && string.Equals(enumSubject.Name, ownerName, StringComparison.Ordinal)
            && ownerType is { } knownEnumType
            && _program.Types.IsEnum(knownEnumType)
            && ownedEnumMatch.Arms.Any(arm =>
                arm.Condition is EnumPatternExpression { BindingName: { } bindingName } pattern
                && _program.Types.GetEnum(knownEnumType).Variants.First(
                    variant => variant.Name == pattern.VariantName).PayloadType is { } payloadType
                && _program.Types.ContainsOwnedStorage(payloadType)
                && TransfersOwnerName(
                    arm.Body,
                    bindingName,
                    payloadType,
                    anyPath: anyPath)))
        {
            return true;
        }

        if (expression is EnumMatchExpression enumMatch
            && TransfersOwnerName(
                enumMatch.Subject,
                ownerName,
                isResult: false,
                ownerType: ownerType,
                anyPath: anyPath))
        {
            return true;
        }

        // A runtime transfer flag covers the arms that keep the owner.
        if (anyPath
            && expression is EnumMatchExpression alternativeMatch
            && alternativeMatch.Arms.Any(arm => TransfersOwnerName(arm.Body, ownerName, ownerType, anyPath)))
        {
            return true;
        }

        if (expression is WhenExpression { Subject: { } whenSubject }
            && TransfersOwnerName(
                whenSubject,
                ownerName,
                isResult: false,
                ownerType: ownerType,
                anyPath: anyPath))
        {
            return true;
        }

        if (expression is IfExpression conditional)
        {
            var thenTransfers = TransfersOwnerName(conditional.Then, ownerName, ownerType, anyPath);
            var elseTransfers = conditional.Else is not null
                && TransfersOwnerName(conditional.Else, ownerName, ownerType, anyPath);
            return anyPath
                ? thenTransfers || elseTransfers
                : Shared.FunctionTypeBindingPolicy.OwnershipAlternativesTransfer(thenTransfers, elseTransfers);
        }

        if (expression is not WhenExpression whenExpression)
        {
            return false;
        }

        var fallbackTransfers = TransfersOwnerName(whenExpression.Else, ownerName, ownerType, anyPath);
        return anyPath
            ? fallbackTransfers || whenExpression.Arms.Any(arm => TransfersOwnerName(arm.Body, ownerName, ownerType, anyPath))
            : Shared.FunctionTypeBindingPolicy.OwnershipAlternativesTransfer(
                fallbackTransfers,
                whenExpression.Arms.All(arm => TransfersOwnerName(arm.Body, ownerName, ownerType, anyPath)));
    }

    private bool FlowTransfersOwnerName(
        FlowExpression flow,
        string ownerName,
        BoundType? ownerType,
        bool anyPath = false)
    {
        BoundType? currentType = flow.Source is NameExpression sourceName
            ? _locals.TryGetValue(sourceName.Name, out var sourceValue)
                ? sourceValue.Type
                : string.Equals(sourceName.Name, ownerName, StringComparison.Ordinal)
                    ? ownerType
                    : null
            : null;
        var currentIsOwner = flow.Source is NameExpression ownerSource
            && string.Equals(ownerSource.Name, ownerName, StringComparison.Ordinal);

        foreach (var target in flow.Targets)
        {
            if (_program.ContainerIntrinsics.TryGetValue(target, out var intrinsic)
                && intrinsic == ContainerIntrinsicKind.OwnedArrayPush)
            {
                // The typed push stores an owner in the array even though it
                // has no declared move parameter. Enum-arm cleanup must
                // release the original subject's ownership on that path.
                return TransfersOwnerName(target.Arguments[0], ownerName, isResult: true, ownerType: ownerType,
                    anyPath: anyPath);
            }

            if (!TryResolveFlowTargetFunction(target, currentType, out var function))
            {
                currentType = null;
                currentIsOwner = false;
                continue;
            }

            if (currentIsOwner && FunctionConsumesOwnedHeapInput(function))
            {
                return true;
            }

            var parameters = function.AdditionalParameters ?? [];
            if (parameters.Count == target.Arguments.Count)
            {
                for (var index = 0; index < parameters.Count; index++)
                {
                    if (parameters[index].Ownership == BoundFunctionInputOwnership.Move
                        && TransfersOwnerName(
                            target.Arguments[index],
                            ownerName,
                            isResult: true,
                            ownerType: ownerType,
                            anyPath: anyPath))
                    {
                        return true;
                    }
                }
            }

            currentType = function.ReturnType;
            currentIsOwner = false;
        }

        return false;
    }

    private static bool CallTransfersOwnerName(
        CallExpression call,
        BoundFunction function,
        string ownerName)
    {
        var parameters = function.AdditionalParameters ?? [];
        var additionalArgumentOffset = call.Arguments.Count == parameters.Count ? 0 : 1;
        if (FunctionConsumesOwnedHeapInput(function)
            && additionalArgumentOffset == 1
            && call.Arguments[0] is NameExpression inputName
            && string.Equals(inputName.Name, ownerName, StringComparison.Ordinal))
        {
            return true;
        }

        for (var index = 0; index < parameters.Count; index++)
        {
            if (parameters[index].Ownership == BoundFunctionInputOwnership.Move
                && call.Arguments[additionalArgumentOffset + index] is NameExpression argumentName
                && string.Equals(argumentName.Name, ownerName, StringComparison.Ordinal))
            {
                return true;
            }
        }
        return false;
    }

    private bool TransfersOwnerName(
        BlockBody body,
        string ownerName,
        BoundType? ownerType = null,
        bool anyPath = false)
    {
        foreach (var statement in body.Statements)
        {
            var (expression, isTransferDestination) = statement switch
            {
                BindingStatement binding => (binding.Value, true),
                FieldAssignmentStatement assignment => (assignment.Value, true),
                IndexAssignmentStatement assignment => (assignment.Value, true),
                ReturnStatement { Value: { } value } => (value, true),
                ExpressionStatement expressionStatement => (expressionStatement.Expression, false),
                _ => (null, false)
            };
            if (expression is not null
                && TransfersOwnerName(
                    expression,
                    ownerName,
                    isResult: isTransferDestination,
                    ownerType: ownerType,
                    anyPath: anyPath))
            {
                return true;
            }
        }

        return body.Value is not null
            && TransfersOwnerName(body.Value, ownerName, isResult: true, ownerType: ownerType, anyPath: anyPath);
    }

    private string? GetBlockTransferredOwnerName(BlockBody body)
    {
        foreach (var statement in body.Statements)
        {
            var expression = statement switch
            {
                BindingStatement binding => binding.Value,
                ExpressionStatement expressionStatement => expressionStatement.Expression,
                _ => null
            };
            if (expression is null)
            {
                continue;
            }

            var transferredName = GetBlockResultTransferredOwnerName(expression);
            if (transferredName is not null)
            {
                return transferredName;
            }
        }

        return body.Value is null ? null : GetBlockResultTransferredOwnerName(body.Value);
    }

    private static string? CommonTransferredOwnerName(string? left, string? right)
    {
        return left is not null && string.Equals(left, right, StringComparison.Ordinal)
            ? left
            : null;
    }

    private GlobalString AddGlobalString(string text)
    {
        var bytes = Encoding.UTF8.GetBytes(text);
        var name = "@.slg.str." + _activeUnitToken + "." + _stringId.ToString(CultureInfo.InvariantCulture);
        _stringId++;
        EmitGlobalLine($"""{name} = private unnamed_addr constant [{bytes.Length.ToString(CultureInfo.InvariantCulture)} x i8] c"{EscapeLlvmBytes(bytes)}", align 1""");
        return new GlobalString(name, bytes.Length);
    }

    private static string GetPlainText(Expression expression, int line, int column)
    {
        if (expression is not StringExpression str)
        {
            throw new SollangException($"codegen error at {line}:{column}: expected a string literal");
        }

        var segments = new List<string>();
        foreach (var segment in str.Segments)
        {
            if (segment is TextSegment text)
            {
                segments.Add(text.Text);
                continue;
            }

            throw new SollangException($"codegen error at {line}:{column}: expected a plain string literal");
        }

        return string.Concat(segments);
    }

    private static long ParseNumber(NumberExpression expression)
    {
        return long.TryParse(
            expression.Text,
            NumberStyles.None,
            CultureInfo.InvariantCulture,
            out var value)
            ? value
            : throw new SollangException($"codegen error at {expression.Line}:{expression.Column}: integer literal is out of range");
    }

    private static long DictionaryCapacityForLength(int length)
    {
        return IntDictionaryLayout.CapacityForLength(length);
    }

    private static string SymbolForFunction(BoundFunction function)
    {
        var symbol = Shared.FunctionSymbolIdentity.Create(
            function.ModuleName, function.Name, function.IsLocal, function.Line, function.Column).Symbol;
        return symbol.Any(static c => c > 0x7F)
            ? $"@\"{EscapeLlvmBytes(Encoding.UTF8.GetBytes(symbol))}\""
            : "@" + symbol;
    }

    private static string CanonicalFunctionName(BoundFunction function) =>
        Shared.FunctionSymbolIdentity.CanonicalName(function.ModuleName, function.Name);

    private string NextTemp(string prefix)
    {
        var name = "%" + prefix + _tempId.ToString(CultureInfo.InvariantCulture);
        _tempId++;
        return name;
    }

    private string NextLabel(string prefix)
    {
        // LLVM local values and basic block labels share one function-local
        // namespace. Keep generated block names structurally disjoint from
        // every SSA temporary, even when both use the same semantic prefix.
        var name = "bb_" + prefix + _labelId.ToString(CultureInfo.InvariantCulture);
        _labelId++;
        return name;
    }

    private string CurrentTemp(string prefix)
    {
        return "%" + prefix + (_tempId - 1).ToString(CultureInfo.InvariantCulture);
    }

    private static string EscapeLlvmBytes(byte[] bytes)
    {
        return string.Concat(bytes.Select(static b =>
            b is >= 0x20 and <= 0x7E && b != (byte)'\\' && b != (byte)'"'
                ? ((char)b).ToString()
                : "\\" + b.ToString("X2", CultureInfo.InvariantCulture)));
    }

    private sealed record GlobalString(string Name, int Length);

    private abstract record RuntimeValue(BoundType Type);

    private sealed record RuntimeText(string PointerName, string LengthName) : RuntimeValue(BoundType.Text);

    private sealed record RuntimeFormattedText(IReadOnlyList<RuntimeFormattedTextSegment> Segments)
        : RuntimeValue(BoundType.Text);

    private sealed record RuntimeTextChoice(string TagName, IReadOnlyList<RuntimeValue> Alternatives)
        : RuntimeValue(BoundType.Text);

    private abstract record RuntimeFormattedTextSegment;

    private sealed record RuntimeFormattedTextLiteral(RuntimeText Text) : RuntimeFormattedTextSegment;

    private sealed record RuntimeFormattedTextValue(RuntimeValue Value) : RuntimeFormattedTextSegment;

    private sealed record RuntimeInt(BoundType IntegerType, string ValueName) : RuntimeValue(IntegerType)
    {
        public RuntimeInt(string valueName) : this(BoundType.Int, valueName) { }
    }

    private sealed record RuntimeFloat(BoundType FloatType, string ValueName) : RuntimeValue(FloatType);

    private sealed record RuntimeBool(string ValueName) : RuntimeValue(BoundType.Bool);

    private sealed record RuntimeTask(
        BoundType TaskType,
        BoundType? InputType,
        BoundType ResultType,
        string HandleName,
        string ContextName,
        BoundFunction? RuntimeFunction = null,
        string? DiagnosticHeaderName = null)
        : RuntimeValue(TaskType);

    private sealed record RuntimeProducerStream(
        BoundType StreamType,
        BoundType ElementType,
        string ContextName,
        string NextName,
        string DropName,
        bool IsEvent)
        : RuntimeValue(StreamType);

    private sealed record RuntimeStruct(BoundType StructType, string ValueName, bool HasStackField = false) : RuntimeValue(StructType);

    private sealed record RuntimeEnum(BoundType EnumType, string ValueName) : RuntimeValue(EnumType);

    private sealed record RuntimeBox(BoundType BoxType, BoundType ElementType, string PointerName)
        : RuntimeValue(BoxType);

    private sealed record RuntimeReference(BoundType ReferenceType, BoundType ElementType, string PointerName)
        : RuntimeValue(ReferenceType);

    private sealed record RuntimeDynTrait(
        BoundType DynType,
        string DataPointerName,
        string VtablePointerName)
        : RuntimeValue(DynType);

    private sealed record RuntimeIntSlice(string PointerName, string LengthName) : RuntimeValue(BoundType.IntSlice);

    private sealed record RuntimeInlineSlice(
        BoundType SliceType,
        BoundType ElementType,
        string PointerName,
        string LengthName)
        : RuntimeValue(SliceType);

    private sealed record RuntimeStaticIntArray(
        string PointerName,
        string LengthName,
        int AllocatedLength,
        RuntimeContainerStorage Storage = RuntimeContainerStorage.Stack,
        BoundType? ArrayType = null)
        : RuntimeValue(ArrayType ?? BoundType.StaticIntArray);

    private sealed record RuntimeStaticTextArray(
        string PointerName,
        string LengthName,
        int AllocatedLength,
        RuntimeContainerStorage Storage = RuntimeContainerStorage.Heap,
        BoundType? ArrayType = null)
        : RuntimeValue(ArrayType ?? BoundType.StaticTextArray);

    private sealed record RuntimeStaticInlineArray(
        BoundType ArrayType,
        BoundType ElementType,
        string PointerName,
        string LengthName,
        int Length,
        int AllocatedLength,
        RuntimeContainerStorage Storage = RuntimeContainerStorage.Heap)
        : RuntimeValue(ArrayType);

    private sealed record RuntimeDynamicIntArray(
        string PointerName,
        string LengthName,
        string CapacityName,
        RuntimeContainerStorage Storage = RuntimeContainerStorage.Heap)
        : RuntimeValue(BoundType.DynamicIntArray);

    private sealed record RuntimeArena(string PointerName, string UsedName, string CapacityName)
        : RuntimeValue(BoundType.Arena);

    private sealed record RuntimeArguments(string LengthName)
        : RuntimeValue(BoundType.Arguments);

    private sealed record RuntimeMappedBytes(
        BoundType MappedType,
        string DataPointerName,
        string LengthName,
        string BasePointerName,
        string MappedLengthName)
        : RuntimeValue(MappedType);

    private sealed record RuntimeSourceText(
        string DataPointerName,
        string LengthName,
        string BasePointerName,
        string MappedLengthName)
        : RuntimeValue(BoundType.SourceText);

    private sealed record RuntimeDynamicInlineArray(
        BoundType ArrayType,
        BoundType ElementType,
        string PointerName,
        string LengthName,
        string CapacityName,
        RuntimeContainerStorage Storage = RuntimeContainerStorage.Heap)
        : RuntimeValue(ArrayType);

    private enum RuntimeContainerStorage
    {
        Heap,
        Stack
    }

    private sealed record RuntimeIntDictionary(
        string PointerName,
        string LengthName,
        string CapacityName,
        RuntimeContainerStorage Storage = RuntimeContainerStorage.Heap)
        : RuntimeValue(BoundType.IntDictionary);

    private sealed record RuntimeIntDictionaryView(string PointerName, string LengthName, string CapacityName)
        : RuntimeValue(BoundType.IntDictionaryView);

    private sealed record RuntimeInlineDictionary(
        BoundType DictionaryType,
        BoundType KeyType,
        BoundType ValueType,
        string PointerName,
        string LengthName,
        string CapacityName,
        RuntimeContainerStorage Storage = RuntimeContainerStorage.Heap)
        : RuntimeValue(DictionaryType);

    private sealed record RuntimeBitSet(BoundType BitSetType, string PointerName)
        : RuntimeValue(BitSetType);

    private sealed record RuntimeMutableContainerReference(
        BoundType TargetType,
        string PointerAddress,
        string LengthAddress,
        string CapacityAddress)
        : RuntimeValue(TargetType);

    private sealed record RuntimeMutableStructReference(BoundType TargetType, string PointerAddress)
        : RuntimeValue(TargetType);

    private sealed record DictionaryFindResult(string FoundName, string SlotName, string H2ByteName);

    private sealed record RuntimeUnit() : RuntimeValue(BoundType.Unit)
    {
        public static RuntimeUnit Instance { get; } = new();
    }

    private sealed record BlockResult(RuntimeValue? Value, string EndLabel, LocalScope ExitScope);

    private sealed record RuntimeFlowBinding(string Name, RuntimeValue Value);

    private sealed record RuntimeFlowResult(RuntimeValue? Value, RuntimeFlowBinding? Binding, string Ok);

    private sealed record MutableContainerSlot(
        string PointerAddress,
        string LengthAddress,
        string CapacityAddress,
        StackAllocationPlan? StackAllocation);

    private sealed record LocalScope(
        Dictionary<string, RuntimeValue> Locals,
        HashSet<string> MutableLocals,
        HashSet<string> BorrowedMutableLocals,
        HashSet<string> BorrowedOwnedLocals,
        Dictionary<string, HashSet<string>> MovedOwnedStructFields,
        Dictionary<string, MutableContainerSlot> MutableContainerSlots,
        Dictionary<string, string> MutableStructSlots,
        Dictionary<string, string> MutableScalarSlots,
        Dictionary<string, string> ReadonlyCaptureBorrowPointers,
        Dictionary<RuntimeValue, string> ReadonlyValueSlots,
        Dictionary<string, string> BorrowedOwnedTransferFlags,
        List<TerminatingOwnedCleanupObligation> TerminatingOwnedCleanupObligations);

    private sealed record TerminatingOwnedCleanupObligation(
        long BindingId,
        string? BindingName,
        RuntimeValue Value,
        string? RetainedFlag,
        string? ExcludedProjectedPath);

    private sealed record LoopContext(
        string ContinueLabel,
        string BreakLabel,
        LocalScope OuterScope,
        List<(LocalScope Scope, string Label)>? ContinueEdges,
        List<(LocalScope Scope, string Label)>? BreakEdges,
        Action<LoopControlKind, string>? CaptureContinuationEdge = null,
        int StreamSourceCallerDepth = -1,
        LocalScope? StreamSourceSurvivor = null);

    private sealed record RuntimeBlockInvocation(
        string ItemName,
        IReadOnlyList<(string Name, BoundType Type)> AdditionalItems,
        IReadOnlyList<Statement> Body,
        LocalScope CallerLocals,
        IReadOnlyDictionary<string, BoundFunction> CallerFunctions,
        BoundFunction? CallerFunction,
        BoundType ResultType,
        bool OwnsItem,
        IReadOnlyList<LocalScope>? CallerAsyncScopes = null,
        RuntimeCallbackLoopAuthority? LoopAuthority = null);

    private sealed record RuntimeStreamCallSite(
        LocalScope Locals,
        IReadOnlyDictionary<string, BoundFunction> Functions,
        BoundFunction? Function,
        IReadOnlyList<LocalScope>? AsyncScopes = null,
        RuntimeCallbackLoopAuthority? LoopAuthority = null);

    private sealed record RuntimeCallbackLoopAuthority(
        IReadOnlyList<LoopContext> Loops,
        IReadOnlyList<AsyncHiddenScope> HiddenScopes);

    private sealed record RuntimeCallbackLoopBoundary(
        RuntimeCallbackLoopAuthority Authority,
        LocalScope ProducerLocals,
        IReadOnlyList<LocalScope> ProducerSnapshots,
        LocalScope CallerLocals,
        IReadOnlyList<LocalScope> CallerSnapshots);

    private readonly Stack<RuntimeCallbackLoopBoundary> _callbackLoopBoundaries = new();
    private readonly Stack<LocalScope> _streamProducerCallers = new();

    private RuntimeCallbackLoopAuthority CaptureCallbackLoopAuthority() =>
        new(_loopContexts.ToArray(), _asyncHiddenScopes.ToArray());

    private void DropAbandonedCallbackProducerScopes(
        LoopContext target, IReadOnlyList<(LocalScope Scope, string Name)> callbackDroppedBindings)
    {
        var boundaries = _callbackLoopBoundaries.TakeWhile(boundary =>
            boundary.Authority.Loops.Any(loop => ReferenceEquals(loop, target))).ToArray();
        if (boundaries.Length == 0) return;

        var active = CaptureLocals();
        var retainedHidden = boundaries[^1].Authority.HiddenScopes;
        var scopes = boundaries.SelectMany(boundary =>
                new[] { boundary.ProducerLocals }.Concat(boundary.ProducerSnapshots))
            .Concat(_asyncHiddenScopes
                .Where(hidden => !retainedHidden.Any(retained => ReferenceEquals(retained, hidden)))
                .SelectMany(hidden => new[] { hidden.Scope }.Concat(hidden.Mirrors)))
            .Distinct<LocalScope>(ReferenceEqualityComparer.Instance).ToArray();
        var survivor = target.StreamSourceSurvivor ?? target.OuterScope;
        var dropped = new List<(LocalScope Scope, string Name)>();
        var obligations = new List<TerminatingOwnedCleanupObligation>();
        try
        {
            foreach (var scope in scopes)
            {
                RestoreLocals(scope);
                foreach (var (name, value) in scope.Locals.Reverse())
                {
                    if (scope.BorrowedMutableLocals.Contains(name) || scope.BorrowedOwnedLocals.Contains(name))
                        continue;
                    if (survivor.Locals.Keys.Any(survivorName =>
                            AsyncScopeSharesBinding(scope, name, survivor, survivorName))
                        || callbackDroppedBindings.Any(binding =>
                            AsyncScopeSharesBinding(scope, name, binding.Scope, binding.Name))
                        || dropped.Any(binding => AsyncScopeSharesBinding(scope, name, binding.Scope, binding.Name)))
                        continue;
                    DropOwnedLocal(name, value);
                    dropped.Add((scope, name));
                }
                foreach (var obligation in scope.TerminatingOwnedCleanupObligations.AsEnumerable().Reverse())
                {
                    static bool SameObligation(TerminatingOwnedCleanupObligation left,
                        TerminatingOwnedCleanupObligation right) =>
                        left.BindingId == right.BindingId
                        && left.ExcludedProjectedPath == right.ExcludedProjectedPath
                        && left.RetainedFlag == right.RetainedFlag;
                    if (survivor.TerminatingOwnedCleanupObligations.Any(
                            other => SameObligation(obligation, other))
                        || obligations.Any(other => SameObligation(obligation, other)))
                        continue;
                    DropTerminatingOwnedCleanupObligation(obligation);
                    obligations.Add(obligation);
                }
            }
        }
        finally
        {
            RestoreLocals(active);
        }
    }

    private abstract record RuntimeStreamSink;

    private sealed record RuntimeStreamConsumer(RuntimeBlockInvocation Invocation) : RuntimeStreamSink;

    private sealed record RuntimeStreamStage(
        BlockFunctionCallStatement Call,
        BoundFunction Function,
        RuntimeStreamSink Next,
        RuntimeStreamCallSite CallSite,
        IReadOnlyList<RuntimeValue> AdditionalArguments,
        IReadOnlyList<string>? AdditionalArgumentNames = null) : RuntimeStreamSink;

    private sealed record RuntimeUserStreamStage(
        BlockFunctionCallStatement Call,
        BoundFunction Function,
        RuntimeStreamSink Next,
        LocalScope StateLocals,
        RuntimeStreamCallSite CallSite,
        IReadOnlyList<RuntimeValue> AdditionalArguments,
        string CancellationSlot) : RuntimeStreamSink;

    private sealed record RuntimeStreamTerminalStage(
        BlockFunctionCallStatement Call,
        BoundFunction Function,
        RuntimeStreamCallSite CallSite,
        IReadOnlyList<RuntimeValue> AdditionalArguments,
        IReadOnlyList<string>? AdditionalArgumentNames = null) : RuntimeStreamSink;
}

