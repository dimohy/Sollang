namespace Sollang.Compiler.Semantics;

internal sealed record SemanticFunctionReuse(
    string Identity,
    string ModuleName,
    IReadOnlyDictionary<string, string> Bindings,
    IReadOnlyDictionary<string, string> CapturedBindings,
    IReadOnlyDictionary<string, string> TypeNames);

internal sealed record SemanticSpecializationReuse(
    string Identity,
    string? TemplateIdentity,
    string Name,
    string ModuleName,
    BoundFunctionKind Kind,
    string? InputName,
    string? InputType,
    BoundFunctionInputOwnership InputOwnership,
    string ReturnType,
    string? BlockInputName,
    string? BlockInputType,
    string? BlockResultType,
    string? StreamElementType,
    string? SpecializedType,
    string? SpecializedSecondaryType,
    string? SpecializedTertiaryType,
    int? SpecializedValue,
    bool IsStandardLibrary,
    bool IsLocal,
    bool IsPublic,
    bool IsAsync);

internal sealed record SemanticStaticArrayReuse(
    int Id,
    string ElementType,
    int? Length);

internal sealed record SemanticReusePlan(
    byte[] DeclarationFingerprint,
    IReadOnlyList<SemanticStaticArrayReuse> StaticArrays,
    IReadOnlyDictionary<string, SemanticFunctionReuse> Functions,
    IReadOnlyDictionary<string, string> ResolvedCalls,
    IReadOnlyDictionary<string, string> ContextualNumericTypes,
    ILookup<string, KeyValuePair<string, ContainerIntrinsicKind>> ContainerIntrinsicsByOwner,
    IReadOnlyDictionary<string, SemanticSpecializationReuse> Specializations,
    string? MainModuleName,
    IReadOnlyDictionary<string, string>? MainBindings,
    IReadOnlyList<Diagnostics.SemanticWarning> Warnings);
