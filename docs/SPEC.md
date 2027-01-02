# Sollang Language Specification

Status: implemented living specification
Updated: 2026-09-03

This document is the living specification for Sollang. Normative language
rules follow the current compiler and executable examples; historical design
rationale is retained where it still explains the accepted syntax.

This is the authoritative specification for AI consumers as well as human
readers. `AI_SLG_BEST_PRACTICES.md` is the single AI syntax and coding-style
guide and points here for detailed contracts. When language, ownership, effects, API, CLI,
or target behavior changes, update the relevant section here and the affected
grammar, examples, and verification contracts in the same change. Keep run
results, completion percentages, defect histories, and session notes outside
the specification. Describe target implementation limits explicitly.

## Current Boundary

The implemented language includes:

- expression-first bindings, fluent calls, functions, local functions,
  structured control flow, block roles, compile-time ranges, and interpolation;
- fixed-width and target-sized numerics, contextual Unicode-scalar character
  literals, strict UTF-8 `Text`, raw strings,
  nominal structs/enums/traits, associated types, type/value generics, `box`,
  static trait dispatch, and explicit owned `dyn<Trait>` dispatch;
- generic fixed/growable arrays and Swiss-table dictionaries, checked places,
  readonly references with inferred origins, mutable borrows, move paths,
  deterministic recursive drop, and structured async/parallel ownership;
- multi-file namespaces/imports, visibility, deterministic projects/products,
  packages/workspaces, path/Git/registry dependencies, and reproducible locks;
- canonical scalar and affine async/random-access file I/O, portable paths and
  directory snapshots, child processes, memory maps, and explicit user-value
  serialization through `sys.file.BinarySerializable`;
- a parser-backed formatter, language server, VS Code integration, and native
  `sollang test` harness generation; and
- a Sollang-written compiler pipeline from lexer/parser/CST/AST through
  semantics, typed IR, ownership, LLVM emission, and Windows/Linux native
  toolchain orchestration.

Self-hosting verification requirements are documented in `STAGE3_COMPILER.md`;
completion must be established from current-source verification evidence.
Browser WebAssembly remains a supported output target with a deliberately
narrower host-capability surface. Publishing/signing services, broader codecs,
and richer editor features are product extensions, not implicit language rules.

## Core Goals

- Provide a beautiful, simple, and powerful source language.
- Parse and tokenize source code very effectively.
- Compile through LLVM into highly optimized native executables.
- Keep the compiler pipeline efficient from source text to final executable.
- Support cross-platform native output from the beginning.
- Prefer clear compile-time errors over silent fallback behavior.
- Use the latest .NET and latest C# Preview features for the compiler
  implementation unless a later constraint requires otherwise.

## Non-Goals

- No tracing garbage collector, implicit reference counting, or hidden owner
  duplication in the safe language surface.
- No class inheritance, implicit null, or implicit runtime dispatch.
- No silent target fallback, target-dependent ABI serialization, or unchecked
  safe indexing.
- No private grammar embedded inside block roles or package manifests.
- No requirement that bootstrap-maintenance tooling be written in Sollang when
  the Sollang compiler can already consume the canonical generated product.

## Compilation Model

The intended compilation pipeline is:

```text
source text
-> lexer
-> parser
-> AST
-> semantic model
-> typed IR
-> LLVM IR
-> optimized object code
-> linked native executable
```

The pipeline must avoid unnecessary intermediate forms. Each stage should exist
because it makes diagnostics, semantic analysis, optimization, or LLVM lowering
meaningfully better.

For a native build, the requested output path and its optional LLVM sidecar
`<output>.ll` are final publication targets. The compiler claims both target
paths before emitting LLVM, writes LLVM and the linked executable to unique
same-directory stages, and publishes the complete executable only after
emission and linking succeed. `--keep-temps` publishes the complete LLVM stage;
without that flag, the LLVM stage is discarded. Emission or linking failure
preserves pre-existing final artifacts. Each final file is replaced as a complete file;
the executable and LLVM sidecar are two separate publications, not one atomic
pair. Output-path claims and stages are owned by the invocation and released
when it finishes.

On Windows, the PE process entry calls the ordinary `sollang_start` program
function, then calls `ExitProcess` with its returned status. Program cleanup and
output flushing finish inside `sollang_start` before process termination. A
return from the initial operating-system thread alone does not complete the
program while another native thread remains alive. The callable program entry
continues to return its status to embedding and audit callers; shared libraries
do not contain a PE process entry. Linux and browser entry contracts retain
their target-specific return behavior.

Structured control flow is retained through typed IR. An `if` owns ordered
`then` and optional `else` regions plus its Bool condition. LLVM lowering then
creates explicit basic blocks and branches; it creates a merge `phi` only when
the conditional is value-producing. This keeps branch-local type, ownership,
and lifetime analysis independent of target-specific CFG text emission.
A completed conditional used as a following flow's input retains its branch
result type. Whitespace between the closing branch and the continuation does
not change that type. The following call has its own result type; a Unit-returning
consumer does not turn its conditional input into Unit.
Independent effectful calls and control regions retain source order even when
their value dependencies would otherwise allow topological reordering.
Nested value conditionals compose by using the innermost result-producing merge
block as the predecessor of an enclosing `phi` input.
Only arms whose emitted control flow continues contribute a join value or a
branch to that join. A returning arm emits no later result store, branch-local
cleanup, or merge branch. These rules also apply to conditionals inside
interpolation. Conditions read their canonical Bool value, including primary
and additional parameters and mutable local reads.

Self-hosted mutable scalar loops use an explicit memory form before LLVM
optimization: one non-escaping entry-block `alloca` represents each mutable
binding chain, rebinds are ordered stores, and reads are ordered loads. A
`while` condition tree is regenerated in the header so every iteration observes
the latest stored value. Logical `and` and `or` lower to short-circuit branches
rather than eager bitwise evaluation; `not` exchanges the continuation targets,
and a call-valued leaf executes only when its path is reached. An enum, boolean,
or subject `when` leaf is evaluated through the same selected
block and merge its result before the enclosing logical continuation. Its
subject and selected arm are evaluated on that path, and its existing payload
ownership and cleanup rules still apply. LLVM may then
promote the slot to SSA and synthesize
the loop-carried `phi`; the language semantics do not require a heap allocation
or expose this intermediate representation.

## First Program

The first valid Sollang program is:

```sollang
main {
    "dimohy" => name
    print("Hello, $name")
}
```

Expected stdout bytes:

```text
Hello, dimohy
```

`print` does not append a newline. `println` is the current newline-producing
convenience.

Global function aliases resolve to the actual canonical declarations: the
three `sys.io` input/output functions, `sys.random.seed` and `sys.random.below` (as
`seedRandom` and `randomBelow`), the six integer-file functions in `sys.file`,
and the parallel execution and worker-query functions in `sys.runtime`.
An alias retains its target's visibility, effects, source identity, and body.
A missing target is an unresolved declaration, never an implicit runtime call.
A full program requires every canonical alias target even when its main body
does not call that alias. A global function whose name conflicts with an alias
is rejected. Declaration signature, reserved-name, effect-name, and trait
implementation errors precede alias admission; alias admission precedes
function-body validation and LLVM emission. Partial semantic analysis APIs
remain usable without loading the complete standard library.

The canonical `sys.io.print` and `sys.io.println` declarations use the display
printer rules for supported scalar values. Canonical `println()` also accepts
no value and emits only a newline. These rules apply equally to qualified calls
and global aliases; an ordinary function named `println` keeps its own declared
parameters, result, and body.

The current extended example is:

```sollang
getName: -> Text {
    "dimohy"
}

square: Int -> Int {
    it * it
}

main {
    getName() => name
    7 -> square => num
    "Hello, $name. square = $num" -> print
}
```

Expected stdout bytes:

```text
Hello, dimohy. square = 49
```

The one-input function can also name its input explicitly:

```sollang
square n: Int -> Int {
    n * n
}
```

The current cumulative input and loop example is:

```sollang
main {
    "n = ? " -> readInt => n

    1..9 -> each i {
        n * i => value
        "$n x $i = $value" -> println
    }
}
```

With stdin `9`, the expected stdout bytes are:

```text
n = ? 9
9 x 1 = 9
9 x 2 = 18
9 x 3 = 27
9 x 4 = 36
9 x 5 = 45
9 x 6 = 54
9 x 7 = 63
9 x 8 = 72
9 x 9 = 81
```

The same loop can omit the item name and use the default binding `it`:

```sollang
main {
    "n = ? " -> readInt => n

    1..9 -> each {
        n * it => value
        "$n x $it = $value" -> println
    }
}
```

The executable `main` wrapper can be omitted. These top-level statements are
compiled as the main body:

```sollang
getName() => name
7 -> square => num
"Hello, $name. square = $num" -> sys.io.print
```

The input and output functions can also be addressed by their canonical module
path:

```sollang
"n = ? " -> sys.io.readInt => n

1..9 -> each i {
    n * i => value
    "$n x $i = $value" -> sys.io.println
}
```

The current conditional form keeps the condition as the value flowing into a
block function-like control expression:

```sollang
"n = ? " -> readInt => n

n < 1 or n > 9 -> if {
    "n must be 1..9" -> println
} else {
    1..9 -> each i {
        n * i => value
        "$n x $i = $value" -> println
    }
}
```

For multi-branch value selection, `when` is an expression:

```sollang
grade score: Int -> Text {
    when {
        score >= 90 { "A" }
        score >= 80 { "B" }
        score >= 70 { "C" }
        else { "F" }
    }
}
```

When every arm compares the same value, the value can flow into `when` once:

```sollang
grade score: Int -> Text {
    score -> when {
        >= 90 { "A" }
        >= 80 { "B" }
        >= 70 { "C" }
        else { "F" }
    }
}
```

## Initial Syntax Direction

Sollang starts with an explicit `main` block instead of a fully general function
declaration. Local bindings do not use `let`, `var`, or a declaration keyword:

```sollang
getName: -> Text {
    "dimohy"
}

square: Int -> Int {
    it * it
}

main {
    getName() => name
    7 -> square => num
    "Hello, $name. square = $num" -> print
}
```

For short executable scripts, the `main` wrapper may be omitted:

```sollang
getName() => name
7 -> square => num
"Hello, $name. square = $num" -> print
```

Rationale:

- `main { ... }` is shorter than `fn main() { ... }`.
- `value => name` keeps local binding aligned with the language's expression-first
  direction.
- `"Hello, $name"` keeps string interpolation direct and familiar.
- `it * it` introduces the smallest one-input numeric function without deciding the
  final numeric tower.
- `getName: -> Text { ... }`, `square: Int -> Int { ... }`, and
  `square n: Int -> Int { ... }` introduce the smallest zero-input and one-input
  function declaration shapes.
- `getName() => name` and `7 -> square => num` make returned values bindable
  without hiding the flow behind assignment syntax. A bare function name is not
  an invocation.
- `"..." -> print` makes the primary data flow visible at the call site.
- The executable entry point can be explicit with `main { ... }` or implicit
  when top-level executable statements are present.
- The parser can recognize the first complete program with a tiny grammar.
- The syntax leaves room for full functions, modules, and effects later.
- Braces avoid indentation-sensitive block parsing.

## Initial Grammar

The initial grammar is deliberately small:

```ebnf
source_file  := trivia* namespace_declaration? import_declaration* function_declaration* (main_block | statement*) trivia* eof
namespace_declaration := "namespace" path statement_end
import_declaration := "import" path ("as" identifier)? statement_end
function_declaration := path identifier? ":" function_signature (block_function_body | function_body)
function_signature := "->" type_annotation? | type_annotation? "->" type_annotation?
block_function_body := "block" identifier ":" type_name "{" statement* "}"
function_body := "{" function_declaration* statement* expression "}" | "=>" expression | "->" expression | "=" "intrinsic"
main_block   := "main" block
block        := "{" statement* "}"
statement    := guard_loop_control_statement | loop_control_statement | each_statement | binding_statement | index_assignment_statement | field_assignment_statement | expression_statement | block_function_call
block_function_call := range_or_logical_expression "->" path identifier? block
each_statement := "each" identifier "in" range_expression block
binding_statement := identifier "=" expression statement_end | expression newline* "=>" identifier "!"? statement_end
index_assignment_statement := expression newline* "=>" identifier "!"? "[" expression "]" statement_end
field_assignment_statement := expression newline* "=>" identifier "!"? "." identifier statement_end
expression_statement := expression statement_end
loop_control_statement := ("break" | "continue") statement_end
guard_loop_control_statement := range_or_logical_expression "->" "if" ("break" | "continue") statement_end
statement_end := newline+ | "}" lookahead
range_expression := logical_or_expression ".." logical_or_expression
expression   := flow_expression
flow_expression := range_or_logical_expression ("->" (if_flow_target | while_flow_target | when_flow_target | fold_flow_target | standard_generic_enum_flow_target | path flow_target_call?))*
standard_generic_enum_flow_target := ("Option" "<" type ">" | "Result" "<" type "," type ">") "." identifier flow_target_call?
flow_target_call := "(" argument_list? ")"
range_or_logical_expression := range_expression | logical_or_expression
if_flow_target := "if" block_body ("else" block_body)?
while_flow_target := "while" block_body
when_flow_target := "when" "{" subject_when_arm+ "else" when_arm_body "}"
fold_flow_target := "fold" expression (identifier "," identifier)? block_body
when_expression := "when" "{" when_arm+ "else" when_arm_body "}"
when_arm := when_condition when_arm_body
when_condition := subject_when_condition | logical_or_expression
subject_when_arm := subject_when_condition when_arm_body
subject_when_condition := subject_comparison expression | range_expression
subject_comparison := "==" | "!=" | "<" | "<=" | ">" | ">="
when_arm_body := "=>" expression | "->" expression | block_body
block_body := "{" statement* expression? "}"
logical_or_expression := logical_and_expression ("or" logical_and_expression)*
logical_and_expression := value_flow_comparison_expression ("and" value_flow_comparison_expression)*
equality_expression := comparison_expression (("==" | "!=") comparison_expression)*
comparison_expression := additive_expression (("<" | "<=" | ">" | ">=") additive_expression)*
value_flow_comparison_expression := value_flow_expression (("==" | "!=" | "<" | "<=" | ">" | ">=") additive_expression)*
value_flow_expression := equality_expression ("->" ordinary_value_flow_target)* "?"*
additive_expression := multiplicative_expression (("+" | "-") multiplicative_expression)*
multiplicative_expression := unary_expression (("*" | "/" | "%") unary_expression)*
unary_expression := "not" unary_expression | "box" unary_expression | "-" unary_expression | primary
call         := path "(" argument_list? ")"
argument_list := expression ("," expression)*
path         := identifier ("." identifier)*
type_name    := identifier
type_annotation := type_name | "[" type_name ";" "~" "]" | "{" type_name ":" type_name "}"
primary      := atom postfix_suffix*
postfix_suffix := ("!"? "[" expression "]") | ("." identifier) | "?"
atom         := when_expression | bool_literal | call | array_literal | dictionary_literal | "(" expression ")" | string_literal | character_literal | number_literal | identifier
array_literal := "[" type_name ";" ("~" | number_literal "~") "]" | "[" expression ("," expression)* ","? ";" "~" "]" | "[" expression ("," expression)* "]" | "[" expression ";" number_literal "]"
dictionary_literal := "{" type_annotation ":" type_annotation (";" (number_literal "~" | "<=" number_literal | dictionary_entries (";" "<=" number_literal)?))? "}" | "{" dictionary_entries (";" "<=" number_literal)? "}"
dictionary_entries := dictionary_entry (("," newline* | newline+) dictionary_entry)* ","?
dictionary_entry := expression ":" expression
bool_literal := "true" | "false"
character_literal := "'" (unicode_scalar | "\\" ("0" | "b" | "f" | "n" | "r" | "t" | "\\" | "'" | "\"")) "'"
number_literal := decimal_digit+
string_literal := "\"" string_part* "\"" | "\"\"\"" raw_string_text* "\"\"\""
string_part  := string_text | interpolation
interpolation := "$" identifier | "$(" expression ")"
```

Notes:

- The atom's final `identifier` alternative excludes the bare expression
  keywords `not`, `box`, `when`, `map`, `true`, and `false`. Their dedicated
  expression forms commit before a name expression; the same spellings remain
  valid binding names after `=>`. In particular, `true()` and `false()` do not
  become calls because boolean literals are classified before call parsing.
- `raw_string_text` is always literal text. `$name` and `$(expression)` are
  interpolation only inside an ordinary quoted string; raw strings preserve
  those bytes unchanged and never perform binding or expression resolution.
- For a raw string expression whose content starts with `LF` or `CRLF`, the
  closing delimiter must begin on a new line after only spaces or tabs. That
  indentation has the same width as the opening delimiter's UTF-16 column
  minus one. Each nonblank content line must have that exact indentation
  prefix; remove it, normalize `CRLF` to `LF`, and join the content lines with
  `LF`. Whitespace-only content lines become empty lines. The opening newline
  and the newline immediately before the closing indentation are excluded.
  Inline raw strings, including content beginning with a lone `CR`, keep their
  content unchanged. These expression rules do not normalize raw string tokens
  consumed as native-library or COM metadata.
- An ordinary quoted string ends with its closing quote on the same source
  line; an unescaped `CR`, `LF`, or `CRLF` before that quote is an unterminated
  string lexical error. Raw strings may contain source newlines. A raw string
  without its matching quote run reports an unterminated raw string lexical
  error, distinct from an ordinary unterminated string.
- Identifier and bare `$name` scanning use the same UTF-16 BMP character
  categories: an underscore or letter starts a name; underscores, letters, and
  decimal digits continue it. Other characters end the name, and a `$`
  followed by a nonletter such as an emoji or symbol remains literal text.
  Supplementary scalars do not form identifier characters in this contract.
- Numeric literal digits are ASCII `0` through `9`; Unicode decimal digits
  may continue identifiers where the identifier category permits them, but do
  not start or continue a numeric literal.
- Literal punctuation tokens in both compiler implementations come from
  `syntax/sollang.lexer`. The SLG lexer uses the generated literal text,
  rule-index, and token-ID tables and selects the longest matching literal;
  source-level punctuation lookup tables are not separate authorities.
- Outside a literal, a valid UTF-8 scalar that cannot start a token is one
  invalid token spanning its complete byte sequence. Diagnostics for an invalid
  or supplementary scalar must not slice through a UTF-8 sequence.
- `build` and `format` use the same syntax diagnostic formatter. Lexical and
  parse failures report their one-based source line and UTF-16 column on stderr
  and stop before native code generation. File-backed `build` parse errors
  include the source path before `parse error`; lexical errors do not. Diagnostic
  paths use the normalized absolute caller path, independently of cache state.
  Physical canonical paths used for source de-duplication and cache identity do
  not replace these labels; an explicitly supplied extended path remains explicit.
  When a
  statement is followed by another token without `CR`, `LF`, `CRLF`, `}`, or
  end of input, both compilers report `expected end of statement` at that
  token. The SLG parser reports this from a failed generated `StatementEnd`
  rule at the final diagnostic token. When a required expression is missing
  after an arithmetic operator or an argument delimiter, both compilers report
  `expected expression`; an unfinished block still reports `expected RightBrace`
  and a call missing only its close reports `expected RightParen`. In expression
  position, bare `when` requires `LeftBrace`, bare `map` requires an Identifier
  mode, and an unsupported map mode reports `map expects 'read' or 'write'`.
  When a build
  includes multiple invalid source files, it reports only the first
  syntax failure in the selected source order. Malformed UTF-8 source bytes
  produce a lexical error at the first invalid byte's one-based line and
  UTF-16 column, in both `build` and `format`, without replacement decoding.
  For that location, `CR`, `LF`, and `CRLF` each advance one source line;
  `CRLF` is one newline even when it precedes the invalid byte.
  A UTF-8 BOM at the start of a source file or formatter stdin is an encoding
  marker and is removed before lexing, formatting, and source diagnostics.
  Other encoding markers, including UTF-16 BOMs, do not change the required
  UTF-8 source encoding and fail at the first invalid UTF-8 byte.
- `grammar build` removes an initial UTF-8 BOM from each lexer and grammar
  input before parsing and source hashing. Its generated source SHA-256 hashes
  the UTF-8 lexer text, `\n---grammar---\n`, and grammar text after normalizing
  `CRLF`, `CR`, `LF`, form feed, NEL, line separator, and paragraph separator
  to `LF`. Vertical tab is preserved in this hash. Specification lines are
  still separated by `CR`, `LF`, or `CRLF`; hash normalization does not split
  a comment at a Unicode separator.
- Language-server diagnostic and formatting positions are zero-based UTF-16
  positions. `CR`, `LF`, and `CRLF` each advance one logical line. A formatting
  edit never splits an original `CRLF` pair merely because its `LF` is a common
  suffix of the original and formatted text; applying the returned edit must
  reproduce the formatter's complete output, including normalized line endings.
- A single-quoted character literal contains exactly one Unicode scalar or one
  supported escape. It is a contextual integer literal: it defaults to `Int`
  and adopts an integer destination such as `UInt8` or `CodePoint` when its
  scalar value fits. An explicit numeric conversion checks the decoded scalar;
  range diagnostics show its decimal value. Empty, multi-scalar, malformed UTF-8,
  surrogate, and unsupported-escape forms are lexical errors. Character errors
  retain the opening quote location. Empty or multiple scalars report
  `character literal must contain one Unicode scalar`; unsupported escapes report
  their offending escape before a missing closing quote is considered. A missing
  scalar or closing quote at a newline or EOF reports `unterminated character literal`.
  CLI and language-server messages use the same classification.
- `CR`, `LF`, and `CRLF` each form one newline token and can separate
  statements. A line comment ends before any of those newline forms.
  Newline is a statement separator, not an indentation rule.
- Parenthesized call arguments may start on the following line and continue as
  comma-separated lines; newlines inside the parentheses do not end the call.
- Array literals may place their opening item, comma-separated items, `; ~`,
  and closing bracket on separate lines. This keeps raw multiline strings and
  other structured values readable without changing their element order.
  Ordinary fixed array literals allow a final comma, including a single
  element such as `[value,]`; the comma does not create another element.
- An empty static literal may use `[]` when its element type is supplied by a
  return, argument, field, or other array context. `[T; ~]` remains the explicit
  empty growable owner; contextual `[]` never implies growable storage.
- Call-argument context is ordinal and covers the complete declaration. The
  first parameter and the declaration's second-and-later parameter chain are
  one logical sequence, so `[]` in any argument position inherits the exact
  corresponding slice, fixed-array, or growable-array ABI before codegen.
- A one-element growable value array requires the explicit trailing comma
  `[value,; ~]`; `[T; ~]` remains the typed-empty form. The comma removes the
  value/type ambiguity in the same way a trailing comma distinguishes a
  one-element tuple in languages that provide tuple literals.
  A named element type that cannot be resolved in the typed-empty form is a
  semantic error before LLVM generation.
- Semicolons are not statement separators. The array surface uses `;` for
  repeated fixed arrays such as `[0; 8]`, growable seeds such as `[1, 2; ~]`,
  and typed-empty growable arrays such as `[Int; ~]`.
- The parser gives `[value; N]` and `[value; Count]` fixed-repeat syntax priority
  over the general comma-separated item alternative. Reference and self-host
  parsers must accept the same form.
- The repeated value in `[value; N]` may be any inline copyable value. Its
  element type is inferred from `value`; owned and nested-container values are
  rejected because repetition would duplicate ownership.
- Checked file compilation performs syntax validation before semantic,
  typed-IR, ownership, or LLVM preparation. A rejected parse may retain
  recovery nodes for diagnostics, but those partial nodes cannot enter later
  compiler phases.
- A fixed value literal retains its concrete element count through an immutable
  or mutable binding. `[10, 20]` and `[10; 2]` are `[Int; 2]`;
  `["one", "two"]` is `[Text; 2]`. Binding does not erase the count to an
  unspecified `N` or change the storage shape.
- A function's fixed-array argument must match the declared concrete length.
  When both lengths are known, a mismatch is rejected before LLVM emission.
  The rule applies to the primary input and every additional input.
- A concrete type annotation `[T; N]` carries an exact nonnegative length.
  Struct initialization accepts a compatible owned array only after proving a
  literal count or emitting a runtime equality check before ownership transfer.
  `[T; N]` does not expose growable operations.
- `mut [T; N]` borrows the fixed payload for indexed replacement without
  transferring ownership. Because the length is invariant, this borrow uses
  the fixed-array slice ABI and cannot resize or replace its storage.
- Braces are the only block delimiters.
- Field, index, mutable-index-view, and propagation suffixes form one repeated
  postfix chain and associate from left to right. Dot and index suffixes may be
  freely interleaved, so `symbols![1].payload![0]` means
  `((symbols![1]).payload)![0]` without requiring grouping parentheses.
  The same receiver chain applies inside `$(expression)` interpolation; each
  field or index reads the result of the preceding suffix.
  Grouping parentheses preserve the enclosed place, so
  `(symbols[1].payload)[0]` reads an element of the selected payload.
- Expression operands are evaluated recursively from inner to outer, and
  sibling operands and call inputs are evaluated from left to right as written.
  Typed IR consumers must reference the concrete value-producing node rather
  than a transparent syntax wrapper; generated LLVM definitions therefore
  dominate every use without changing source evaluation order.
- If `main { ... }` is omitted, remaining top-level statements after function
  declarations are treated as the executable main body.
- A function whose body is a single expression uses `=> expression` instead of
  an outer body block. `->` is reserved for value flow.
- A statement-level expression followed by `=> name` introduces a local binding
  in the current block.
- `source -> path item? { ... }` introduces a block-function call. Built-in
  `each`, `repeat`, and `fold`, user-defined result roles, and the standard
  `parallel`/`tryParallel` roles use this surface. The following brace block is
  the call marker, so empty parentheses are omitted.
- `condition -> if { ... } else { ... }` introduces the current conditional
  expression form. The value flowing into `if` must be `Bool`.
- `condition -> unless { ... }` is the statement-only inverse guard. It runs
  the block only when the Bool condition is false and is the canonical form for
  validation failures; an empty `if` success branch followed by `else` is
  redundant.
- A newline may precede `and` or `or`. The line-leading operator continues the
  preceding boolean expression, so a long condition can end with a separately
  visible `-> if` continuation without changing precedence or evaluation order.
- `when { condition => value else => fallback }` is the preferred multi-branch
  expression form. Block arms remain valid for multi-statement bodies.
- `value -> when { >= limit => value else => fallback }` is the subject-value
  shorthand for ordered comparisons against one value. The subject value is
  evaluated once.
  A readonly integer reference is read as its integer value; relational and
  range arms retain that value's width and signedness.
- `value -> when { start..end => value else => fallback }` checks inclusive
  integer ranges against the subject value. Half-open `..<` uses the same
  subject-arm shape.
- In a one-input function using the default input binding `it`, a subject-style
  `when` without an explicit subject uses `it` as the subject. Explicitly named
  inputs should still use `input -> when { ... }`.
- `range -> fold initial acc, item { nextAcc }` returns the final `Int`
  accumulator value. The compiler checks the source first, then requires
  both `initial` and the continuing body result to be `Int`. These checks
  also apply when the source is an array or the loop has no iterations.
- `+`, `-`, `*`, and `/` require matching numeric types; `%` is integer-only.
  Inside interpolation, a numeric literal on the right takes the validated
  left operand type when that context permits it. Entry expressions, function
  arguments, and nested control blocks apply the same operand type and width.
- Unary `-` accepts a signed numeric operand.
- A numeric conversion checks its argument count, operand type, and literal
  range before its result type is checked for string interpolation display.
- Parentheses group expressions.
- `#` starts a line comment outside string literals.
- numeric comparison operators require compatible numeric operands and return
  `Bool`. Floating-point comparisons use ordered predicates at the operand's
  `Float32` or `Float64` width, including inside interpolation in entry code,
  function arguments, and nested control blocks. A bare integer-shaped literal
  in a floating comparison or arithmetic context is emitted as a floating
  operand of that width. `Text == Text` and
  `Text != Text` compare UTF-8 contents, not the
  backing pointer/length aggregate identity. Text equality is allocation-free,
  rejects mixed operand types, and does not imply lexical ordering; use an
  explicit text comparison API when ordering is required. The same content
  comparison applies inside interpolation in entry code, function arguments,
  and nested control blocks.
  Interpolated operands compare their rendered contents. Each operand's holes
  are evaluated once, in source order, before the next operand is evaluated.
  A transient operand uses stack storage and introduces no heap owner.
- `and` and `or` short-circuit and require `Bool` operands. Aggregate literals
  passed to calls within an operand evaluate their field initializers in source
  order on that operand's selected branch, before the call. The same storage
  copying and ownership-transfer rules apply as in ordinary calls. If both operands
  are invalid, report the left operand first and stop after that error.
  When an invalid operand is itself a binary expression, report the operand's
  operator token position, including inside parentheses and interpolation.
  Inside an interpolation expression, validate an inner binary operator before
  the enclosing operator. Among independent operand errors, report the left
  expression first.
- `not` requires a `Bool` operand.
- `value -> function` is parsed as a fluent flow expression with `value` as the
  source. The value on the left remains the function input.
- `value -> function()` remains accepted as compatibility syntax, but empty
  parentheses are no longer preferred for receiver-only flow calls.
- Standard generic enum variants are flow targets. Prefer
  `value -> Result<T, E>.Ok` and `value -> Option<T>.Some` when the flowing value
  is the payload; these are equivalent to the direct constructor forms.
- A payload-free enum variant is already a value, not a callable constructor.
  Resolution and reachability must not synthesize a function call for it merely
  because the variant has a name token; only a variant with a declared payload
  type may participate in constructor-call resolution.
- A match arm returning an explicit payload-free variant does not transfer its
  subject's bound payload into that result. Only the result constructor's own
  payload expression supplies runtime payload storage and ownership transfer.
- A specialized generic enum variant whose payload type is `Unit` may be constructed without
  a payload argument and matched without a payload binding. A non-`Unit`
  payload still requires its pattern binding; this exception does not discard
  an owned or reference-bearing payload.
- A payload-bearing nominal enum constructor applies its declared payload type
  through transparent call wrappers. Bare integer literals retain the full
  declared width, and `[]` can initialize a declared zero-length fixed array.
- `->` never creates a binding. Bind results with `=>`: `7 -> square => num`.
- `1..9 -> each i { ... }` iterates an inclusive integer range and introduces
  `i` only inside the loop body.
- `1..9 -> each { ... }` uses `it` as the default loop item binding.
- Runtime `each` completes as `Unit`, including at a function or branch tail.
  Its array receiver and callback operands do not supply the enclosing branch's
  result. Collection comprehensions and ordinary user-defined block functions
  retain their declared value contracts.
- Array `each` borrows its element. A non-copyable element that owns storage
  cannot be transferred into another owning container through that binding or
  an owned field projection. Extract an owner with `take` before transferring
  it; copyable fixed-storage values keep their ordinary value-copy behavior.
- An unnamed array produced for `each` stays alive across all iterations,
  including `continue`. The loop releases it once on exhaustion (including
  an empty input), `break`, or an early return from the body. Named array
  owners retain their enclosing lifetime. An array `fold` likewise borrows
  its source until the accumulator is complete. It releases an unnamed
  owner once on exit, including when it returns the initial value for an
  empty input. A named source remains usable after the fold.
- The complete expression immediately before `-> each` determines the role's
  element type. In `receiver -> make(argument) -> each item { ... }`, `item`
  has the element type of `make`'s result; neither the receiver nor an
  additional argument may replace that source because of AST traversal order.
- Function declarations are currently expression bodies with either no input or
  one primary input plus explicitly typed additional inputs. A one-input
  function uses `it` when no input name is supplied, and uses the supplied name
  in `square n: Int -> Int { ... }`.
- An impl declaration with a typed primary input and no `self` is an associated
  function whose primary value is `it`; only an explicit `self` declaration
  defines an instance method. The typed-primary form has default ownership;
  `move` or `mut` requires `self`.
- A local function may omit its primary input type, return type, or both by
  leaving the corresponding signature slot empty: `map value: -> Int`,
  `map value: Int ->`, or `map value: ->`. A non-public top-level function may
  do the same only when exactly one function or `main` scope consumes it.
  Public, generic, impl, multiply-consumed, conflicting, and underconstrained
  signatures remain explicit.
- Path-qualified function declarations remain valid, such as
  `sys.io.print value: Text -> Unit { ... }`, but standard library source now
  prefers file-level `namespace` declarations.
- `= intrinsic` declarations are reserved for the standard library's lower
  runtime boundary.
  A resolved runtime intrinsic retains its intrinsic identity for both direct
  and flow calls. In particular, canonical `sys.file.borrowText` constructs a
  borrowed `SourceText` from the input pointer and length, with no owned mapping;
  it never requires a separately emitted ordinary function. An unrelated
  user function with the same leaf name remains an ordinary resolved call.
- Function declarations may appear at the start of another function body. These
  local functions are scoped to the containing function and nested functions
  below it; they are not visible from `main` or unrelated functions.
  A local declaration may use a qualified name such as `internal.step`.
  Direct and fluent calls resolve its complete source path in the nearest
  lexical scope; equal prefixes do not make distinct declarations aliases.
  Local functions may declare type parameters or integer value parameters with
  the same explicit signature and constraint rules as top-level functions.
  Their instances retain the actual lexical parent, its visible readonly
  captures, and its concrete type arguments. An inner type parameter shadows
  an outer parameter of the same name; sibling declarations preserve the
  enclosing parameter environment. Uninstantiated local templates have no
  validated body to restore, while their concrete instances participate in
  semantic cache restoration with their complete lexical identity.
- A source file may declare one namespace before imports and function
  declarations. Top-level single-segment function declarations in that file are
  qualified by the namespace.
  The program entry keeps the namespace of its unique executable source when
  sources are combined. A source-level library alias and its imported native
  functions retain that importing module identity and remain internal; equal
  aliases in different modules do not share declaration identities.
  If an ordinary module import and a library import use the same alias in one
  source file, qualified references resolve through the ordinary module import
  first. Native export lookup must not capture those module references.
- Several explicitly supplied source files may declare the same namespace. They
  form one logical module: private top-level declarations and nominal types are
  visible across its files, while imports remain file-local. `Type.Variant`
  references and payload constructor calls resolve an enum declared in any
  fragment of that module. A lexical value with the owner's name retains its
  projection, and `alias.Type.Variant` follows the explicit import rather than
  a same-named local enum. Import aliases expose enum variants from every
  fragment, retaining the declaring enum's visibility and payload contract.
  An inherent
  `impl Type` may live in a different fragment from `Type`; its implicit
  `self`, field access, and direct method calls use the same canonical nominal
  type and ABI. Input paths are normalized and ordered deterministically;
  duplicate declarations across fragments remain compile errors.
  Namespace identity follows the parsed path segments, so permitted whitespace
  and comments around path separators do not create a different logical module.
- Method dispatch on a field projection uses the projected field's canonical
  receiver type, including reference unwrapping. A structural or array field
  does not inherit its containing nominal type's method owner. For example,
  `self.values -> push(value)` inside `Queue.push` selects the array operation
  when `values` is an array without an explicit matching implementation; a
  nominal field retains dispatch through its own declared type.
  A constructed receiver belongs to its constructed type; fields read inside
  its initializer do not become the receiver. Once the complete receiver type
  is committed, method lookup does not project the earlier lexical root again.
  An impl-method candidate found by an earlier name search must still match the
  actual receiver before it can override a collection operation.
  The same rule applies inside interpolation: resolve an instance method for
  the canonical receiver first, then a visible declared user/native function,
  then a spelling-based collection intrinsic. A selected method's visibility,
  ambiguity, or argument error does not permit fallback to a same-named free
  function. Commit the selected declaration before result and argument type
  inference, ownership checking, and emission; all consumers retain that same
  declaration and canonical receiver identity.
  Reusing a checked body must preserve the selected operation at each call
  site, including array exchange and ownership transfer on array push.
  Each specialized body has its own call sites. A declared method with the
  same name must keep its original binding when the body is reused.
- Imports use the path's final segment as their default alias, so
  `import sollang.compiler.lexer` is equivalent to
  `import sollang.compiler.lexer as lexer`. An explicit `as` may select a
  different alias, such as `import sys.runtime as rt`. Default and explicit
  aliases share the same duplicate-alias diagnostic.
- A `sollang.project` manifest declares a required canonical SemVer 2.0.0
  `version`. Validation consumes the complete version value; trailing line
  breaks or whitespace are invalid. The manifest names the project and either
  one `root` source
  or a nonempty `products` map. The forms are mutually exclusive. Product roots
  are confined existing `.slg` files. `sollang build` searches ancestors;
  `--project` selects a manifest and `--product` selects among multiple products.
- A manifest may contain a `dependencies` map from an import-safe project name
  to an exact relative local directory or manifest path. The key must equal the
  referenced project's name, and that project must expose a same-named product.
  Graph traversal is ordinal and rejects cycles and one-name/multiple-path
  collisions. One source path cannot belong to different packages. A package
  may import only direct dependencies; transitive packages remain visible only
  to the package that declared them.
- A `sollang.workspace` manifest contains one nonempty `members` array of
  relative project directories or manifest paths. Member paths are confined to
  the workspace directory. Project names remain authoritative in each
  `sollang.project`; duplicate member paths or names are rejected. After loading
  and validating each project, canonical absolute manifest paths are compared
  with ordinal case-insensitive identity before package names are compared with
  ordinal case-sensitive identity. Members and the available-package lists in
  selection diagnostics are ordered by ordinal package name. The selected
  package's complete local dependency closure must consist only of declared
  workspace members. Build graph traversal starts with the selected package,
  then visits every remaining member in ordinal package-name order through the
  same canonical-path visited state. Dependency edges require the referenced
  package's same-named product. An independent member uses its same-named
  product when present, otherwise its first product in ordinal name order.
  The graph has no fixed package-count limit.
- `--workspace` selects a workspace and `--package` selects one member. A
  workspace with one member may omit `--package`; a multi-member workspace must
  not choose implicitly. A source-free build inside a declared member discovers
  the enclosing workspace and selects that member.
- `resolve [--project <path> | --workspace <path>]` resolves the package graph
  without selecting a build package. Workspace resolution visits every member
  and writes `sollang.lock` in the workspace directory; explicit project
  resolution writes it in the root project's directory. Implicit product
  selection prefers the project's same-named product, otherwise its first
  product in ordinal name order. Without either option, resolution searches
  ancestors for both manifests and prefers an enclosing workspace over a
  project. Explicit project selection bypasses workspace discovery. Resolution
  refreshes a stale lock using the same deterministic format as build; missing
  option values, conflicting selections and unknown options fail before graph
  or lock effects.
- Local modules resolve relative to the selected product root. The dependency
  name is its first module-path segment; a one-segment import selects its root
  product and deeper paths resolve beneath that product's source directory.
- Workspace package metadata includes every member, but compilation starts
  from only the selected product's root source and recursively loads its
  imports. Unimported member sources are not parsed and do not supply program
  entry points. Every loaded source retains its package identity and resolves
  imports through that package's own direct dependencies. A dependency root
  must declare the imported namespace and contain no executable top-level
  statements. Module import cycles are rejected.
  Source diagnostics preserve the lexical/parser boundary: lexical failures
  report their line and column without a file prefix, while parser failures
  include the loaded source path. A colon requiring a type reports Identifier
  when the type name is missing; a later missing array or block delimiter
  retains its own expected delimiter.
  Metadata input admission distinguishes an empty file from an open or read
  failure before mapping. An empty file reaches the JSON reader as the exact
  empty byte sequence and produces its missing-token diagnostic; it must not
  trigger the nonempty mapped-region trap. Workspace source loading and direct
  library catalog loading share this admission path. Catalog source owners
  retain original metadata bytes separately from owned decoded strings.
  Source library imports are checked after parsing and before namespace or
  dependency entry validation. Unsupported Wasm library imports are rejected
  before interface lookup; supported native targets report a missing interface
  at the library declaration location.
  Each library declaration consumes its statement terminator, so consecutive
  declarations are parsed independently. Native library imports are validated
  in declaration order: a repeated alias is rejected before that declaration's
  interface lookup, and an invalid earlier interface stops processing before
  a later missing interface. Semantic interface diagnostics retain the failing
  export and parameter identity independently of the JSON decoding cursor.
  Export names, qualified-name components, and parameter names follow source
  identifier rules: underscore or a BMP Unicode letter first, then underscores,
  BMP Unicode letters or digits. Native export symbols retain ASCII identifier
  rules. Producing and loading a library preserve this distinction without
  changing the ABI or signature hash material.
  Imported library functions support ordinary calls and value-flow targets.
  Both forms resolve the same qualified alias/export identity and retain the
  declared parameter and result types; nested argument calls keep their own
  target identities.
  Missing or null interface strings, export/parameter arrays, and their object
  entries are rejected as invalid interface data before ABI semantic checks.
  The diagnostic identifies the declaration location, interface path, and
  member path; malformed input must not surface as an unexpected null-reference
  failure.
  JSON field conversion and unmapped-property checks follow property order
  before required-shape and ABI validation. A missing schema value defaults
  to zero and is rejected by the ABI version check; a null root document is
  rejected as empty. Conversion diagnostics retain the complete JSON member
  path and zero-based source byte line/column.
  Typed field checks occur while the JSON reader consumes the value, before
  scanning later properties: a later incomplete document cannot replace an
  earlier conversion or unmapped-member error. Syntax diagnostics retain the
  active export/parameter path, invalid string control byte, and trailing-root
  data location.
- Default standard-library discovery walks ancestors of the selected source
  directory, then the current directory, then the compiler directory. The
  nearest directory containing both a `Sollang.slnx` file and a `stdlib`
  directory wins; incomplete marker pairs are skipped. Native build and test
  paths share this resolver and check a supplied standard-library directory
  before claiming generated build stages. Failure remains explicit.
- A manifest build without `-o` writes to `build/<product>` with the target's
  `.exe` or `.wasm` suffix where applicable. Explicit CLI options override only
  build settings, not manifest identity or root ownership.
- Target selection applies to the emitted product independently of the host's
  path syntax. A Windows host builds `linux-x64` by compiling a Linux object
  and linking it with WSL `cc`; a Linux host uses its local `cc`. Executable
  products linked through WSL receive execute permission; shared libraries
  retain their shared-link contract.
  `linux-arm64` emits AArch64 ELF. A Windows x64 build uses
  `aarch64-linux-gnu-gcc` through WSL to link the AArch64 object.
  A Linux x64 build invokes that cross linker directly. ARM64 shared-library
  interfaces use the `linux-arm64` target name in their file name and header.
  The Linux runtime uses the AArch64 directory metadata layout and futex
  syscall number. Native C calls that pass or return aggregates by value
  require additional AAPCS64 lowering and are rejected before linking.
  On AArch64, AES uses the hardware path when the Linux capabilities include
  both NEON and AES. Without those capabilities it uses the portable AES
  implementation.
  `wasm32-browser` compiles a WebAssembly object and links it with `wasm-ld`,
  exporting `sollang_start`, `sollang_alloc`, and memory without a native entry
  point. The `sollang_browser_write(ptr, len)` and
  `sollang_browser_eprint(ptr, len)` host imports return a nonzero success
  flag, including for zero-length writes, and zero on failure. The runtime
  publishes the requested byte length only on success and rejects lengths
  above `2147483647` before the import. A failed write to either stream,
  including the line feed of `eprintln`, makes `sollang_start` return 1 on
  normal completion. Subsequent successful writes preserve that failure.
  All targets use common checked preparation and target-keyed
  semantic and codegen cache admission. A target-specific linker does not
  replace source, interface, type, diagnostic, or cache validation.
  Blocking prepared-source diagnostics and product target/export checks run
  before codegen cache request capture or lookup. Cache state must not replace
  a source error with an internal metadata-capture failure. Invalid source
  produces its source diagnostic before LLVM output or product staging.
  `run` requires the current native host target before build work begins;
  cross-target build support does not imply cross-target process execution.
  Windows import-library exports are shared by the C# and self-host linkers.
  The kernel32 definition includes `TlsAlloc`, `TlsSetValue`, `TlsGetValue`
  and `TlsFree` for the compute runtime's per-thread output sink.
- `--jobs <n>` accepts a positive `Int` decimal value and bounds compiler
  workers. Zero, signs, non-digits, missing values, and values above
  `2147483647` are rejected before generation. The C# Windows linker bounds
  concurrent optimization processes while retaining its small LLVM partitions;
  explicit CLI configuration takes precedence over `SOLLANG_NATIVE_JOBS`.
  For partitioned Windows builds, `-O1` prepares bitcode before the split and
  optimizes the partitions in parallel. `-O2` and `-O3` also optimize the whole
  module before the split. A single module is optimized directly at its requested level.
- A workspace build without `-o` writes to
  `build/<target>/<package>/<product>` under the workspace root, with the same
  target suffix rules. The workspace manifest is part of incremental input
  identity; deleting its disposable cache never changes source state.
- A manifest build keeps `sollang.lock` beside its project manifest; a workspace
  build keeps it at the workspace root. Path-package source locations are
  relative to that lock directory. With `--locked`, every manifest name requires
  a lock before dependency traversal. A missing dependency reports its resolved
  manifest path. After traversal, the lock must match the complete graph.
  Comparison normalizes CRLF to LF and leaves a matching file unchanged.
  Without `--locked`, workspace builds and `resolve` create or refresh the lock.
  A project build only refreshes an existing lock when the resolved manifest
  filename is `sollang.project` (ordinal, case-insensitive). An alternate
  manifest leaves the sibling lock untouched. Lock writes use UTF-8 without
  a BOM and a sibling temporary file followed by atomic replacement.
- Before claiming stages, the self-host native CLI checks that its final
  LLVM/executable paths and any derived semantic
  cache destination satisfy the file publication contract (1..259 UTF-8 bytes,
  without embedded NUL). Unsupported paths fail before frontend or link work.
  It exclusively claims two short sibling staging paths
  for LLVM and the linked executable. A later build skips an occupied pair
  left by a crashed process rather than deleting paths it does not own. It
  continues through nonnegative signed 32-bit ordinals without a fixed count
  limit, and reports representable-ordinal exhaustion before incrementing past
  the maximum. A non-collision I/O error fails immediately; an executable-stage
  claim failure releases only the LLVM stage claimed by that attempt.
  A known frontend diagnostic removes
  its claimed stages before returning. Unexpected frontend or link failures
  retain their diagnostic stages and do not publish a new final product.
  Object stages belong to the claimed LLVM stage; an occupied object-stage
  name also prevents reuse of that staging ordinal. A successful link releases
  its private object after publication; a failed link preserves it for diagnosis.
  Successful stages are published with `sys.file.atomicReplace`; publication
  is per file, not an atomic transaction across the LLVM and executable pair.
  A staging claim, cleanup, or publication failure is reported explicitly.
  Known lexical, parse, and semantic frontend failures use the emitter's
  diagnostic-only stdout stage. The native CLI relays those diagnostics once
  to stderr, removes its claimed stages, and omits a retained-stage message.
  For a standalone `; sollang semantic error: <message>` line the CLI writes
  `sollang: <message>`. The raw emitter keeps the comment. A missing message
  or a mixture of diagnostics and generated code preserves the stages.
  An empty stage or an arbitrary nonzero child exit does not establish a known
  frontend diagnostic; unexpected emission failures retain their diagnostic
  evidence. Standalone syntax diagnostic APIs continue to write to stderr.
- A native build claims exclusive sibling lock files for both final resources:
  the executable path and its `.ll` path. It claims them before staging and
  holds them through publication, so builds targeting the same output or a
  cross-output pair such as `foo` and `foo.ll` cannot publish concurrently.
  A conflicting claim fails with a diagnostic before staging. The build removes
  only locks it claimed; a lock left by a crashed process fails closed until
  that stale lock is reviewed and removed.
- Before claiming those stages on Windows, the self-host native CLI checks both
  final output paths. It rejects drive-relative paths, empty names, trailing
  dots or spaces, the reserved staging-lock suffix, aliases of differently
  named existing files, and existing directories or other non-file objects.
  An unresolved path is accepted as absent only after its parent directory can
  be inspected and the requested name is not present; an unresolved short-name
  pattern is rejected. These checks precede the first staging file effect.

## Bindings

The preferred binding syntax is:

```sollang
"dimohy" => name
n * i => value
```

There is no `let`, `var`, or declaration keyword.

Initial binding rules:

- `expression => name` introduces an immutable binding.
- `expression => name!` introduces a local mutable owner binding. The `!`
  suffix is part of that local binding and its rooted accesses; it is not added
  to an input parameter declared with the `mut` ownership mode.
- An immutable binding initialized from a mutable binding read adopts the
  mutable slot's final contextually inferred type. It cannot retain an earlier
  provisional numeric-literal type after the slot has converged.
- Name-first `name = expression` is not part of Sollang; every binding uses
  `expression => name`.
- A binding is visible after its declaration statement.
- A binding statement does not supply a block result. An empty block or a block
  ending in a binding without a final value expression has type `Unit`; the
  binding itself retains its inferred or declared storage type. This also applies
  to `when` and `if` arms used for mutable rebinding.
- Referencing a binding before declaration is a compile-time error.
- Reusing the same name in the same scope is a compile-time error for now.
  A transfer that consumes the complete old binding may reuse its name for the
  returned owner. Dependent receiver calls must finish semantic refinement before
  this decision: selected callees, argument bindings, and ownership facts refer
  to the same completed call context. Moving one owned field leaves its source binding live for
  sibling-field access and cleanup; the moved field cannot replace that binding
  under the same name.
  Transferring an owned field into an array or dictionary checks live borrowed
  views and readonly references against that exact field place. A live loan
  from a disjoint sibling field does not prevent the transfer.
  Constant integer index places are identified by numeric value, not literal
  spelling: `0`, `00`, `0_0`, and `-0` identify the same element. A live loan
  from that element prevents its mutation or transfer through any such spelling.
- Mutating container operations require a mutable owner binding with a `!`
  suffix. An anonymous growable array or dictionary may flow directly into
  a readonly or consuming first target. For other calls, including
  `capacity` and `contains`, the compiler first reports that the owner must
  be bound directly so it can be dropped. Parentheses around a branch
  result do not give that result an owner binding.
- A mutably borrowing call remains in that same ownership context when its
  result becomes the source of a following `->` pipeline target.
- Type inference determines the binding's type from the initializer.

The compiler also reports style diagnostics where inference proves a narrower
source form without changing semantics:

- S001: a numeric constructor repeats the type already supplied by context;
  for a generic call, only fixed formal types and types inferred from earlier
  arguments supply that context. This applies to ordinary calls and additional
  flow arguments. An argument's own inferred type and completed-call revalidation
  do not make its required type constructor redundant.
  A variant's declared payload type supplies this context for nominal enums
  and for specialized `Option` and `Result` constructors, including the operands
  of integer arithmetic in the payload.
  In a numeric binary expression without an earlier numeric context, an
  independently typed operand establishes the type for a literal conversion on
  the other side. Two explicit literal conversions then keep the left as the
  type anchor and report only the redundant right conversion. A bare numeric
  literal is contextual and does not make the opposite explicit conversion
  redundant. An established array element contract supplies context to matching
  literal conversions in both arithmetic operands. The first element of an
  inferred array has no earlier array context; an external element contract
  applies to that element as well. A declared numeric call parameter
  supplies context to a bare numeric literal, including literal-valued `if`
  branches. Branch context follows the final value recursively through nested
  branches for scalar integer results. Array-valued branch results infer their
  own element types before joining, so a function's declared array result does
  not make the first explicit numeric conversion within an arm redundant.
  Earlier statements and trailing whitespace or comments do not change scalar
  branch context. The same range check applies to ordinary and instance calls:
  integer and character literals must fit the declared parameter type, and an
  out-of-range literal reports its value and destination bounds. Negative zero
  fits an unsigned destination because its value is zero. An explicit literal
  conversion to that same parameter type reports
  S001; a conversion to a different numeric type is a parameter type error.
  Warnings in interpolation fragments use positions relative to the fragment's
  expression source;
- S002: a `name!` binding is never mutated and should be immutable. Operations
  that require a mutable owner, including a mapped-view `flush`, count as
  writable uses even when they leave the view's bytes unchanged;
- S003: straight-line construction gives a growable array one exact final
  length, so a fixed array value should be used. A `push` reached through an
  `if`, `unless`, `when`, or loop does not establish an exact final length. The
  warning is also suppressed when a downstream parameter requires the
  growable-array type, because the proposed fixed-array rewrite would not
  satisfy that contract. This includes a named source passed to a block
  function such as `mapArray<T, R>` after its parameter types are inferred.
  Passing a writable place to a mutable parameter marks its named owner as
  length-unknown for this analysis, including a member or indexed projection
  and a native ABI parameter. Readonly borrows do not make that transition.
  The same rule applies when a named owner is transferred into an indexed
  array or dictionary element whose declared value type requires a growable
  array. The stored value must still satisfy that exact element type.
  This includes a value transferred by `push` into a growable or bounded
  array: the receiver's declared element type is a required value contract,
  even when the intrinsic has no ordinary function parameter declaration.
  A declared growable function or method result likewise suppresses the
  warning for its returned owner, including an explicit return and the named
  tail value of a source block-function body. Synthetic
  input and `self` symbols do not replace the enclosing declaration's result
  contract when they share its AST node.
  Selected owning `append` and `updated` intrinsics also require the source
  array's growable type and suppress this warning for that declaration.
  Intrinsic `capacity` observation and `reserve` likewise require growable
  storage, including when the operation occurs inside interpolation. A declared
  function with the same spelling follows its selected parameter contract.
  Each fresh declaration has its own construction state. Reusing a name after
  transferring its former owner does not carry the old owner's length or
  downstream growable-type requirement into the new owner, and does not erase
  a warning belonging to the earlier declaration.
  Only a selected container intrinsic changes the construction length. A
  declared function with the same name retains its own type and effects.
- S004: an `if` has an empty success branch and only performs work in `else`;
  use `condition -> unless { ... }`.
- S005: a never-mutated `name!` binding cannot become immutable by merely
  removing `!` because the resulting name is reserved; rename it to a
  non-reserved immutable binding.

S006 is a blocking compiler-integrity diagnostic rather than a style warning.
It reports that a value-producing typed-IR node reached LLVM allocation, load,
or store selection without a canonical storage type. In particular, every
non-empty array literal must be classified as fixed, growable, or bounded
before LLVM emission. S006 must be fixed in semantic typing or typed-IR
projection, never silenced by changing valid Sollang source to a wider type.

S007 is also a blocking compiler-integrity diagnostic. It reports that a
non-empty array's canonical element type disagrees with the type of its first
lowered direct operand. Nested literals inside an element flow do not determine
the array type. Header-layout compatibility is not sufficient: element
identity must remain consistent for indexed access, ownership, drop behavior,
and ABI selection. S007 must be fixed in semantic typing or Typed-IR lowering.

S008 is a blocking compiler-integrity diagnostic for integer arithmetic whose
semantic result width differs from the physical width selected from its lowered
operands. A bare literal paired with an independently typed integer operand
inherits that operand's exact type; for example, `UInt16(value) / 16` is an
i16 operation. Runtime printing widens UInt8 and UInt16 values to the i32 print
ABI explicitly. S008 must be fixed at contextual typing or Typed-IR lowering,
not hidden with a source constructor or backend signature mismatch.

S009 is a blocking compiler-integrity diagnostic for a scalar binding whose
initializer is an unresolved name that is neither a local binding nor a
parameter of the owning function. Function parameters use signature-owned ABI
names (`%arg`, `%arg1`, ...), so immutable aliases of parameters are emitted
through the shared parameter-reference path rather than an invented `%v` SSA
producer. S009 must be fixed in name resolution or ABI-aware value lowering.

S010 is a blocking compiler-integrity diagnostic when an inverse guard's AST
operator identity and Typed-IR opcode disagree. LLVM branch polarity is shared
by entry, named-function, and nested control-region emitters for both direct
and short-circuit conditions. An `unless` body executes only on the false
condition edge in every scope.

Enum `when` completeness is a semantic decision made from the resolved subject
type and source patterns before Typed IR lowering. An explicit enum pattern
requires an enum subject, even with an `else` arm. A non-enum subject is
diagnosed at the subject expression. Relational and range conditions do not
require an enum. Without an `else` arm, a
missing variant is reported at the `when` token with its qualified enum and
variant name. Multiple missing variants follow declaration order. Nominal enums,
`Option<T>`, and `Result<T, E>` share this rule; generated arm counts do not
establish coverage.
Pattern payload inference and coverage share the same source subject and arm
ownership. A retained subject-condition wrapper between an explicit enum
pattern and its arm does not change either identity.

S011 is a blocking compiler-integrity diagnostic when a true enum subject
pattern does not lower to an enum-constructor operand. The validator identifies
an enum pattern by the explicit `EnumPattern` AST child, not merely by the
shared subject-condition wrapper; numeric and relational subject conditions
must remain ordinary binary operations.

S012 is a blocking compiler-integrity diagnostic when a subject `when` control
has no canonical subject operand. Final Typed-IR projection recovers the
nearest preceding canonical integer sibling in the same block when recursive
lowering placed that subject outside a nested control slice, then attaches it to every
relational arm. A block result link only forwards a value when the block itself
is consumed; arm-to-body and unused block-tail links are control structure.

S013 is a blocking compiler-integrity diagnostic when a relational subject arm
has no canonical left operand. Final Typed-IR projection repairs each arm from
its explicit arm-to-control parentage rather than assuming every arm remains
reachable from a sibling chain. The kind-59 AST child keeps enum patterns out
of this binary normalization.

Numeric subject range conditions accept expression bounds, including names,
member reads, and calls, without additional grouping. A complete range
condition takes precedence over an enum-pattern prefix. The subject is read
once before arm selection. Each reached range arm evaluates its lower bound
then its upper bound once before combining both comparisons; a false lower
comparison does not suppress upper-bound effects. Reference-backed scalar
subjects and bounds use their canonical scalar reads without changing the
reference storage ABI.

S014 is a blocking compiler-integrity diagnostic when a member-read node has no
canonical base operand. A resolved field type alone is insufficient: ownership,
addressing, and emitted loads require the exact parameter, local, or enum
pattern payload origin. When recursive lowering omits a payload name node, the
member reconnects to the unique kind-29 pattern binding owned by its enclosing
enum arm; spelling and type compatibility are not used as substitutes.

S015 is a blocking compiler-integrity diagnostic when an ordinary binary node
has no canonical right operand. Both operands must be present and ordered by
their source AST before LLVM selects comparison or arithmetic instructions.
Nested-call recovery may use only an exact same-parent predecessor or direct
continuation edge; it must not guess an operand from a compatible nearby type.

Expression materialization follows one cross-implementation contract:
syntax shape determines that an expression or control value exists before its
concrete type is available. Every concrete managed `Expression` subtype has
exactly one schema-validated mapping to its self-host AST kinds, expected Typed
IR roles, and materialization policy. The managed compiler preserves the
corresponding expression object through semantic inference and emission; the
self-host entry and ordinary-function paths consume the same centralized base,
contextual, and control-shape policies and seal types and operands in later
passes. They must not use provisional type-table membership to decide whether
to create a value or independently maintain AST-to-Typed-IR kind tables.
S080 is a blocking compiler-integrity diagnostic when a standard-library
compilation cannot prepare its required type-registration seeds. The same
compiled definitions supply the managed and self-hosted compilers' predefined
storage shapes and named box eligibility. Intrinsic struct and enum declaration
names share compiled catalogs mapping exact qualified names to `TypeId` member
names. Registration selects the catalog by declaration kind, retains ordinal
case-sensitive matching, and reuses an intrinsic identity without advancing
the ordinary type allocation counter. Unmatched declarations retain their
normal allocation order. The predefined-name binding catalog likewise uses
declared enum identities.
Each managed compilation receives its own mutable copy of these bindings;
aliases retain their spelling, order and case-sensitive resolution. Self-host
compatibility seeding uses the same bindings and generated enum values rather
than a second numeric type-ID table. Runtime alias identities and the generic
parameter base likewise use the declared enum identities, preserving shape
geometry, interning order and parameter ordinals. The `TypeId` declaration also
supplies reference identity names and values to the self-host compiler through
the compiled-policy exporter.
Compiled runtime text definitions preserve their constant values in both
compilers. A quote or interpolation marker in a constant remains literal data
in the generated source. The exporter uses valid raw-string delimiters for
those values and retains the existing bounded ASCII and opt-in multiline
contracts. Raw-string formatting preserves the value for every supported
delimiter width, including shorter quote runs and whitespace inside multiline
literals. Runtime mouse workers, terminal parsing, bounded queue operations,
context allocation and lifecycle cleanup consume the same compiled definitions
on Windows and Linux. The Linux platform preamble declares each shared POSIX
function once for the combined requirements of the reachable runtimes.
Async IO queues, file worker operations, cancellation-safe completion publication,
completion draining and task cleanup also share compiled runtime definitions.
The compatibility reader retains its platform storage behind the same read ABI;
socket-only IO does not acquire a file worker merely to share completion logic.
File-worker queues, state and platform handles follow actual async-file
reachability. Shared completion queues, signals and completion waiter threads
follow either async-file or socket-completion reachability. The asynchronous
scheduler retains its outstanding IO counter even when neither IO capability
is reachable. Socket-only shutdown uses the shared compiled IO teardown body.
Platform IO signals and file-worker lifecycle bodies use compiled definition
groups; file and socket-only shutdown share the IO teardown implementation.
Compiler metadata preserves affine native/COM declarations in nominal and
named-box identity registration, with the same order and alias-qualified names
as ordinary C# type-definition registration. Native/COM function declaration
identity uses its ABI block alias for duplicate checks and error names.
Both compiler backends select worker-backed stream joins through the same
compiled policy over merge/latest mode and EventStream input presence.
Public library scalar ABI admission and names share compiled type bindings;
source declaration spellings retain their own validation and diagnostic order.
Checked intrinsic values obey the same source evaluation order as ordinary
call operands; an earlier guard may return before their checks execute.
A producer's mutable inputs are evaluated before a consuming await or control
expression. Sibling aliases retain this input dependency even when their
source spans overlap.
Library metadata type spans are checked as bytes before constructing Text.
Compute pool scheduling and memory output-sink functions share compiled runtime
definitions. Direct and thread-local callback output remain explicit ABI adapters.
Async open and owned-buffer Task creation consume the same compiled runtime
definitions and operation values in both compilers. Their typed context adapters
retain the file and buffer owners until completion transfers them into either
result variant, or cancellation closes and drops them after native IO stops.
Predeclared task identities come from a compiled binding catalog shared by the
managed type-table constructor and self-host prepared registration. The initial
`Task<Int>` shape reuses `TaskInt`, including repeated and nested task roots,
without advancing the synthetic allocation counter. Unreserved payload types
and distinct stream kinds retain ordinary ordered interning. The catalog names
enum members rather than copying their numeric identities.
Predeclared fixed and dynamic arrays likewise use the compiled storage catalogs
for both semantic registration and compatibility identities. A shared bounded
decoder returns source spans for the identity and element names and the fixed
length; the two consumers retain their own identity spaces. Compatibility
aliases resolve those names through the generated enum and shared name catalogs
without copying member names, element types or lengths into a second table.
Empty or truncated rows, a trailing separator, invalid length digits and length
overflow fail before semantic registry mutation. Preserve dynamic semantic
length `-1` separately from compatibility shape length `0`.
Canonical runtime representations retain their source declaration metadata.
In particular, `sys.file.SourceText` uses its existing canonical runtime type
identity for declaration seeds, fields and references; its original declaration
descriptor still supplies the nominal name and source field metadata. Do not
publish a second empty nominal definition or replace declared field information
with a copied runtime schema. Canonicalization requires the unique exact
intrinsic declaration identity, preserving ordinary same-named declarations.
Identity enum projections require nonnegative `Int32` members without flags
semantics; aliases retain their input values and use the compiled enum's
canonical name on output. Unknown values retain numeric identity diagnostics,
and unknown names return the explicit missing identity `-1`. Generation checks
the compiled source and preserves authored code outside its generated region.
Preparation preserves committed identities, retains the complete registration
result in the emitter context,
and rejects a failed result before target headers or LLVM output. Unrelated
scratch boxes are not named registration seeds. Standalone prepared APIs with
no standard-library source range have no complete-registry or cache-universe
claim; their explicit lightweight boundary does not authorize suppressing a
registration failure in a standard-library compilation.
Source declaration identities are retained separately from canonical runtime
descriptors at the same arena indices. Type metadata uses the retained source
module and declaration coordinates with final field types; builtin runtime
canonicalization does not erase a source definition from the registry. Nominal
field ownership must match those retained coordinates.
Concrete registry membership is selected from final type annotations,
expression and lexical-binding facts, Typed IR and instantiated generic call
arguments/results, together with the required declaration, box and storage
seeds. Selection follows child-type and selected-owner field dependencies.
Successful array-literal facts retain their source coordinates and original
backing type as well as the converted value type. Active concrete backing
types remain registered when contextual conversion produces a growable value.
Backing facts are committed after call and enum argument types are finalized.
Untyped empty array values retain the expected element type in readonly numeric
returns and compatible enum payloads.
Numeric literals in declared array returns inherit the element type, including
readonly array views, before their backing storage is registered. The literal's
extent and independently typed elements retain their own contracts.
An external array element contract applies to every source element. Without
one, the first inferred element establishes the element type for later elements.
Each element completes inference and type admission before the next element is
examined. A known integer element type supplies context recursively to arithmetic
literals and value-control results. Every such literal must fit that integer
type; independently typed values retain their own types. Comparison operands
infer independently. A floating element context does not turn an integer binary
operation into a floating operation. Contextual conversion retains the literal's
original backing extent.
Uninstantiated template facts do not create concrete definitions; unrelated
closed entries in a scratch arena do not establish registry membership.
Invalid selected type coordinates or dependencies fail preparation with S080.
Bare trait identities used as constraints are not value-type definitions;
resolved `dyn` values retain their separate trait-object metadata records.
Product metadata names use the canonical ordered field labels and types,
including products synthesized in function bodies without a linked type list.
Builtin display names apply the shared override table to canonical `TypeId`
enum spellings, then retain that spelling when no override exists. Selected
generic signature roles use the same override/default decision after role validation.
Missing, duplicate, invalid, or extra canonical fields reject the capture.
Type-universe capture consumes the committed registry and its retained source
declaration identities. It validates selected identities and source membership
before capture, and publishes one owned metadata table only when every record
succeeds; a failed capture does not publish a partial table.

S059 is a blocking compiler-integrity diagnostic when a binding has a binary
initializer AST but no corresponding binary Typed IR producer. Consecutive
binary AST nodes are transparent wrappers only when their source spans are
identical: the deepest same-span binary descendant is the canonical producer
and the first different-span or non-binary ancestor is its owner. This coverage
rule applies only to nodes that own an operator token. Angle brackets inside an
exact `TypeAnnotation` span, including the type prefix of a generic enum
constructor, and the balanced outer clause of a `TypeApplicationExpression` or
pipeline `FlowGenericArgument` are generic delimiters, not comparison operators.
The call-argument span begins after that outer clause, so comparison operators
inside arguments retain ownership.
Any surrounding comparison grammar envelope with no remaining operator is
omitted from the self-host AST. The coverage check runs before
LLVM generation and uses
source-global linear indexes rather than rescanning the complete AST for each
binding.

A sequential named branch lowers to a labeled product whose fields are the
final values of its arms. The flat self-host Typed IR represents each arm with
a kind-39 value node whose `operand1` is its final stage, followed by the
kind-37 product node. Entry bodies, ordinary functions, and nested control
regions must all materialize those two steps through the same emitter
authority. A context-specific copy may not omit the arm SSA definition or
substitute the wrapper index for its final value. Parallel branch arms remain
owned by the compute callback path and are not materialized by this sequential
authority.

A bounded-array arm retains its runtime array view while computing its value.
Before insertion into the product, it materializes the declared inline bounded
storage, including its length and backing elements, as any aggregate field does.

A following flow target consumes the completed branch product. A transparent
flow wrapper preserves that product's canonical type and value identity; it
does not substitute the branch's original source value.

A parallel named branch lowers its kind-38 node through one shared runtime
materializer after its callback has been prepared. That materializer owns the
capture environment, compute-group execution, and result-product load for
entry bodies, ordinary functions, and nested control regions alike. Those
contexts may not carry independent copies of the compute-group sequence.

Before checking parallel arms, infer the source's complete materialized value
type. An owned source must be structurally safe to share through the joined
readonly workers. This check follows nested nominal fields, accepts safe
collection owners and immutable `SourceText`, and rejects `Arena` owners.
Reading a readonly `Arena` parameter still produces an `Arena` value contract;
the readonly parameter does not bypass this source check. Source rejection is
reported at the branch before arm-mode or target admission diagnostics.
Within each arm, input-mode admission precedes inference of the complete arm
flow. Validate every stage's arguments before checking that the arm produces a
value and before admitting its targets' parallel effects. Report an earlier
arm's failure before a later arm's failure. Junction stages use the same
canonical input and explicit-argument list as ordinary calls.

For readonly primary-input place admission, every stage in a branch or tap arm
uses the arm's original source expression, as in an ordinary flow chain. A named
place, including a field or index rooted in a name, permits borrowing a transient
current stage result within that chain. Each stage still keeps its actual
immediate input type, value and reference origin; this place fact does not allow
an escaping reference to a temporary. A call, literal or nested flow used as the
original junction source does not become a named place.

Outstanding `Task` values are not shareable inputs or captures. A completed
`await` yields its ordinary payload contract. `Arguments` is a non-owning source
value and may be read by joined branch workers, but it is not a supported local
function capture at this boundary.

Resolved readonly scalar queries such as `len` and `capacity` are flow stages
in their own right. Branch and tap lowering must preserve their source,
position, result type, and following targets. Parallel target metadata keeps
these stages without inventing callable function symbols; only callable stages
contribute function captures and additional parameter contracts. A readonly
captured owner is read through its actual borrowed storage, including when a
query inspects its header directly.

An index read that copies a numeric value or a `Bool` out of an unnamed
owning container releases the temporary owner after the load. Passing the
scalar to another function does not transfer or release that owner again.
Indexing a named or borrowed container preserves its existing lifetime.
A projection that still depends on its parent keeps that parent alive.

Range values use the same kind-31 materializer in entry bodies, ordinary
functions, and nested control regions. The shared operation owns inclusive and
exclusive-end normalization and the two-field product construction; an
emission context may not reconstruct that value independently.
All `Int` endpoints are valid. A half-open range ending at the minimum `Int`
is empty. Its inclusive predecessor cannot fit in `Int`, so its first-class
two-field value uses the canonical empty bounds `start = 0`,
`endInclusive = -1`. Other endpoint normalization is unchanged. Inclusive
`each` and `fold`, including an `each` body that suspends, visit the maximum
`Int` endpoint once and then terminate; an internal cursor must not wrap back
into the range. The same finite cursor rule applies to a positive `Int`
`repeat` count; zero repeats execute no body.

A stream pipeline nested inside a control region uses the same scheduled stream
body as a top-level entry or ordinary function. The enclosing region emits the
pipeline source first, then delegates the terminal and deferred callbacks in
their regional order. Fused stage-call nodes belong to that pipeline and may
not be emitted again by the outer region. Function mutable slots are allocated
once by the owning body schedule; nested delegation must not allocate them a
second time.

Within a stream pipeline, blockless `take(count)` and `skip(count)` calls retain
stream-stage Typed IR identities (`-275` and `-276`) even when the AST places a
synthetic flow node beneath the enclosing call. Entry and ordinary-function
lowering must classify that nested form consistently and link its operands
before stream planning. An array or dictionary `take` remains a collection
mutation (`-213`) and still requires canonical writable owner storage.
The managed compiler normalizes blockless stream stages from the source of
every block call, including calls after an earlier map or filter block. It
retains parsed call identities and publishes the normalized consumer to LLVM
emission; semantic validation alone must not discard those stages at emission.

The terminal `each` callback role may remain type-deferred in Typed IR even
after the preceding stream stage has a concrete value type. LLVM emission
matches that role by its terminal binder identity, materializes its SSA value
from the current stream value, and uses the current value's canonical LLVM
type. A deferred role type must not suppress the definition; a known distinct
role type symbol must not be silently coerced.

Sequential diagnostic Typed IR and production function-parallel Typed IR must
preserve contiguous function ownership after late await materialization. A
synthesized await remains in the function containing its parent and producer;
appending it to the joined arena must not transfer its effect to the final
entry function. Reordering uses one permutation for `parent`, `operand0`,
`operand1`, and `nextOperand`. Generic call and function indexes use that same
permutation before function bindings are published; interpolation indexes and
semantic type indexes retain their own identities. Repeating this ordering
step leaves the arena unchanged.

Late direct-await materialization updates every consuming value edge, including
the terminal result edge of a function body. These consumers share one joined
value; a function returning `T` must never select the pre-await `Task<T>` producer
as its result merely because that producer retains the payload type metadata.

Sequential diagnostic Typed IR and production function-parallel Typed IR must
have identical ordered node inventories for the same prepared source set.
Compiler verification compares both modes directly; the presence of an
emitter-only invariant diagnostic is not by itself evidence that parallel
lowering lost a node.

S016 is a blocking compiler-integrity diagnostic when a conditional node has
then/else structure but no canonical condition operand. LLVM lowering must not
silently omit such a conditional. A pipeline condition may be restored only
from its exact same-parent continuation predecessor, never a nearby value.
S017 is a blocking compiler-integrity diagnostic when a member base's canonical
nominal owner cannot be mapped to a source range. Member projection resolves
the recursive semantic `typeId` first and never indexes source tables from
stale legacy module metadata. Missing or non-nominal canonical base identity is
the same S017 failure; legacy type fields are not an accepted substitute.

S018 is a blocking compiler-integrity diagnostic when an enum `when` match does
not retain a canonical `Option`, `Result`, or nominal enum subject. LLVM enum
lowering must never extract a tag or payload from a container, struct, stale
wrapper, missing operand, or untyped value even when shallow execution happens
not to expose the mismatch.
An exact unique `(origin, module, symbol)` nominal match may canonicalize a
legacy binding into `typeId`; ambiguity is never resolved by first-match order.

S019 is a blocking compiler-integrity diagnostic when a value-producing enum
match has an arm without a canonical result value. The compiler rejects this
Typed IR before value-use analysis or LLVM emission can reference an undefined
match SSA value.

S020 is a blocking compiler-integrity diagnostic when an enum match subject is
a name with neither a same-module parameter ABI identity nor a concrete
producer link. Symbol ordinals are module-local, so a coincidentally equal
ordinal from another module cannot justify emitting an undefined `%vN`.

S021 is a blocking compiler-integrity diagnostic when an enum match subject is
a transparent flow wrapper, return, declaration, control-transfer, or region
node. Those nodes never
materialize an LLVM value; stale contextual enum typing cannot make them valid
subjects. When a value producer shares their AST position, the producer is the
canonical subject.

S022 is a blocking compiler-integrity diagnostic when a value-producing enum
match arm result type differs from the match result type. The match slot uses
the declared function or enclosing value context, and an arm pipeline retains
its final constructor or transformation rather than its initial payload.

S023 is a blocking compiler-integrity diagnostic when a value-producing enum
match arm retains a transparent, non-SSA parser wrapper rather than its
concrete producer. An existing canonical arm result, including a logical
short-circuit join, is authoritative. Standard generic enum flow targets such
as `value -> Result<T, E>.Ok` are semantically rewritten to constructors in
both the surface and CST-backed compiler paths.

S024 is a blocking compiler-integrity diagnostic when a value-producing `if`
has a then or else region without a concrete result value. This is rejected
before LLVM result-slot lowering can index an absent IR node.

S025 is the mandatory result-store boundary diagnostic for every
value-producing control. It reports an invalid concrete source index with its
control and branch identity rather than permitting an emitter bounds crash.

S026 is a blocking compiler-integrity diagnostic when an enum payload binding
type differs from its matched variant's canonical payload type. Repair and
validation apply to stale non-negative ids as well as missing ids.

S027 requires direct fixed or bounded array return literals to inherit the
function's canonical array identity. S028 requires array-valued nominal struct
field initializers to match the declaration's exact dynamic, fixed, or bounded
shape before ABI lowering.

S029 requires a fixed repeat literal `[value; N]` to carry static length `N`,
not the count of lowered seed operands. S030 rejects a terminal `?` binding
that retains the enclosing `Result` instead of its success payload. S031
rejects an unresolved dotted member type once its nominal, field-bearing base
is canonical.

S032 is the mandatory index-assignment boundary diagnostic when an array
target has no canonical element type. Fixed arrays participate in the same
element query as dynamic and bounded arrays. A fixed repeat literal allocates,
stores, and reports its static repeat length rather than its single seed-operand
count, including when the literal is emitted inside a `while`, `if`, or `when`
region.
An expression-bodied enum-match arm computes its result from the final direct
arm expression after pattern and payload binding whose canonical type equals
the arm result type. The payload binding is only the arm input; it is not an
implicit replacement for transformations such as `Err(error) => -error`, and
an unrelated nested enum producer cannot replace an enclosing scalar result.
Struct literal ABI selection uses the literal's canonical nominal owner id.
At a native boundary, `mut AbiStruct` denotes the original writable place, not
a copied value. Local, forwarded, member and indexed places preserve their
address and bounds checks. Native calls nested in control conditions use the
same target binding, parameter ABI classification and result reconstruction as
ordinary calls; entering a `while` or short-circuit region does not change that
contract. Readonly references and by-value ABI aggregates remain distinct.
The builtin `Range` has source-independent field metadata from the shared
`RangeDefinition` schema: `start: Int`, then `endInclusive: Int`. Its constructor
orders named initializers by that schema, and member access validates the exact
owner, ordinal and canonical field type without requiring a source declaration.
A module-local `Range` declaration retains its own nominal identity and fields.
Legacy nominal coordinates are consulted only when that id is absent.
S033 rejects a nominal struct literal whose id has no fields while a
coordinate-equivalent canonical identity owns the declaration field table.
S034 guards the final struct emitter when a field position cannot resolve by
the declaration's explicit ordinal.
S035 guards the equivalent control-region emitter boundary. Struct literals
inside control arms use the canonical owner id, explicit field ordinal, and
the same fixed-array pointer-and-length field ABI as function-body literals.
Fixed-array fields store a `{ptr, i64}` value; their element backing is
separate from the containing aggregate. On the supported native64 and wasm32
targets, this descriptor occupies 16 bytes with 8-byte alignment, including
wasm32 padding before the 64-bit length. Struct field offsets, enum payload
storage and boxed aggregate allocation sizes use this descriptor layout;
element backing sizes remain separate. Collection element alignment follows
the element's ABI alignment, independently of its byte size. A three-byte
aggregate of `UInt8` fields aligns to one byte; a twelve-byte aggregate of
`Int` fields aligns to four bytes. Arrays and dictionary entries use the same
canonical rule for element loads, stores, offsets, and strides.
A fixed literal nested in a struct or
product owns heap backing, and copying a fixed-storage aggregate creates
independent backing for each fixed field. Member projection reads the field
carrier with the canonical static length. S036 rejects that projection when
element or length metadata is not canonical.
Binding a copyable fixed scalar array or fixed-storage struct from a named
value or a named field projection creates independent backing, including a
projection through a borrowed struct reference. The copy decision uses the
projected field type even when its containing struct also owns noncopyable storage;
unrelated owned fields retain their existing borrow and transfer rules.
The copy owns its cleanup; the source retains its
original lifetime. Function bodies and nested control regions apply the same
copy decision and read the resulting copied value.
Placing a copyable fixed-storage name or field projection in a struct or
product initializer does not record a move of its source. Storage/drop
responsibility and the field's value-copy decision remain separate. Explicit
move parameters and owning enum or collection payload transfers keep their
transfer semantics; fixed arrays with owned enum elements are not scalar copies.
An enum match whose every arm returns terminates its enclosing region. S037
guards the match-result boundary against re-emitting a constructor already
defined in a nested arm, which would duplicate an LLVM SSA name.
Fixed-array success payloads extracted by `?` follow the same storage/value
boundary as struct fields: the payload is inline in the enum, while the bound
expression is `{ptr, staticLength}`. S038 rejects missing canonical metadata.
Empty contextual slice views emit `{null, 0}` even though they have no
element operands. A fresh literal used as a borrowed call argument instead
owns temporary backing for the duration of the call, including when empty:
it allocates at least one element's storage, keeps its logical length zero,
and the caller releases that backing after the call. Function, entry, and
control-region emission use the same temporary ownership contract. S039
rejects an empty literal whose array ABI remains unknown at the emitter boundary.
Subject-style `when` controls cannot be their own comparison subject. Late
Typed IR canonicalization repairs either a missing or self-referential subject
from the exact preceding integer producer in the same region. S040 guards that
invariant at the LLVM boundary before an undefined `%vN` can be referenced.
Every non-enum subject arm is then synchronized to that canonical subject even
when both operands are already populated. S013 rejects a stale left operand,
not only a missing one.
Binding/control aliases and arithmetic values must preserve one canonical LLVM
storage class through final Typed IR. A mutable binding initialized by reading
a borrowed name of a copyable struct stores the read value in its own slot.
The initializer retains its reference type for the load. Reads of the new
binding use the slot's value type, and field writes affect the copy.
S041 checks that the initializer's referenced type, the slot type, and its
direct reads agree, and rejects stale aggregate projections. S042 and S044 reject scalar receivers for `len` and `capacity`; S043 rejects a
dotted member whose base crosses its structural source span or becomes scalar.
S045 rejects a partition route product unless every field preserves the exact
canonical `Stream<T>` or `EventStream<T>` wrapper of the partition source.
N001 is a source-style note, not a warning: a control condition whose source
spelling is 45 or more characters and still shares a line with `if`, `unless`, `while`, a
standalone `when` arm, a `partition` predicate, or `if break`/`if continue`
should move the condition to its own line and keep `->` with the control
keyword. Short `and`/`or` conditions stay inline. User sources may keep the
note; repository sources wrap those lines. Qualified semantic names do not
inflate the source-style length. `sollang format` wraps inline `if`, `unless`,
and `while` conditions using the same lexical boundary.
Formatting treats ordinary and raw string contents as literal data. Control
arrows inside those literals do not select code-layout rewrites; formatting
must preserve the literal value.
Formatting validates lexical input before rewriting, then validates the resulting
formatted syntax. Lexical failures refer to the original input; syntax failures
refer to the formatted text. Diagnostics retain their source bytes and selected
issue through CLI reporting instead of re-analyzing a different source.
Nonraw line boundaries use Unicode whitespace trimming, including trailing
whitespace in line comments. This does not expand lexical whitespace outside
literals and comments beyond the language lexer contract.
Trailing spaces and tabs on nonblank raw-string content lines are part of
that value; indentation adjustment must not trim those suffixes.
Indentation shifts leave empty raw-string lines empty. When reducing indentation,
remove at most the shift width from the leading Unicode whitespace, counting
UTF-16 characters rather than UTF-8 bytes.
N002 is a source-style note for redundant parentheses around an entire
single- or multi-line `if`, `unless`, or `while` condition. Write
`ready and active -> if {` rather than `(ready and active) -> if {`.
When formatting nested conditions, remove each redundant opening and closing
parenthesis by its source position, independently of pair discovery order.
Parentheses that group only part of a condition remain significant and are
not reported. `sollang format` removes only the redundant whole-condition
pair even when its opening and closing tokens are on different lines.
Diagnostic module names come from the source's top-level namespace declaration.
Comments, string contents, and declarations inside a body do not establish a
module name. LF, CRLF, and CR line endings preserve the same namespace identity,
and trivia between dotted path segments does not appear in the diagnostic name.
Regular value transformations bind as logical and comparison operands, while
control-flow targets consume the completed condition. Therefore
`ready and text -> predicate -> if { ... }` means
`ready and (text -> predicate)`, and `text -> len < limit` means
`(text -> len) < limit`, without redundant grouping parentheses. Control and
junction targets such as `if`, `while`, `when`, `branch`, and `partition`
remain at the outer flow precedence.
Fixed-point inference treats a preceding `Range` or other provisional type as
unresolved and updates an already-recorded partition expression when the
canonical product becomes available.
Flow intrinsics are recognized only from top-level identifiers after `->`.
Therefore a local named `capacity` is an ordinary binding, and numeric slice
bounds are written as literals rather than referenced as nonexistent SSA values.
LLVM integer constants never preserve source digit separators. All scalar,
container, index, capacity, interpolation, and control-region literal paths use
the shared canonical integer writer; booleans use `1` and `0`.

E20 partial-move joins track only bindings live across the branch join or loop
back-edge. Later reads include the enclosing block result and arguments or
operands evaluated after the branch in the same value-flow expression. Returning
an owned field as a branch value does not consume live sibling fields or erase
the owner before these reads. A binding introduced inside an arm/body is dead at region exit and
does not require artificial field reinitialization.
The same scope boundary applies to borrowed-view liveness at an owner move:
an earlier use of a loop-local view does not keep that view live across the
next iteration. Actual later uses and loans retained outside the loop still
prevent the conflicting move.
Function scopes can own cleanup and participate in complete-move analysis, but
they are not control regions. A termination query applies only to a nested
control region; it must not climb through a function owner's `-1` parent as if
that parent were another function boundary.
Ordinary explicit numeric generic applications include the normalized integer
value in concrete body identity, independently of the runtime input type.
Digit separators and leading zeros do not create distinct value identities.
Different explicit values remain distinct when their concrete types coincide.
The call target owns its generic clause; comparisons in ordinary arguments
or preceding flow inputs do not supply value-generic arguments.
Infer the primary flow source before specializing a target's value parameters.
A consumed binding read in that source takes precedence over a missing value
argument at the target.
A value parameter constrained by `where N: Int` has type `Int` in body
expressions, including conditional results, before IR specialization.
An explicit integer value argument belongs to the concrete function's
compile-time binding environment. Specialization substitutes that constant
for resolved body names and symbolic fixed-array extents, including array
repeat counts and names inside interpolation or control expressions.
Deferred value-generic signatures, including `ref [T; N]`, bind the concrete
integer and inferred element type before checking argument compatibility.
Contextual fixed-array and bounded-array checks use the same resolved repeat
count as array inference, with the value environment scoped to its function.
Value parameters do not occupy runtime signature slots, and callers do not
append their numeric generic arguments to the runtime argument list.
Calls inside interpolation use the same target-owned value identity and
body specialization as ordinary calls.
The mutable-container ABI carrier is declared from
actual mutable-parameter use independently of dynamic-array use, because fixed
arrays have no capacity field and therefore pass their canonical two-field
value by pointer; growable and bounded carriers use the three-address form.

Fixed-array type annotations accept a numeric or generic length: `[T; N]` and
`[T; Length]`. Bounded inline storage remains the distinct `[T; <= N]` form.
Bounded-array storage layout uses checked Int32 arithmetic for element bytes,
the aligned data offset and the final aligned size. An overflowing operation
rejects the type with `bounded array storage layout exceeds the Int32 size limit`;
the compiler must not publish a wrapped size or continue LLVM generation.
Bounded-dictionary storage applies the same checked Int32 limit to bucket-count
rounding, entry bytes, aligned offsets and final inline size. Overflow rejects
the type with `bounded dictionary storage layout exceeds the Int32 size limit`.
Type creation and restored type registration use the same layout calculation;
neither may publish a wrapped layout or report an unexpected compiler failure.
The generated grammar must retain the numeric alternative even though array
expressions have their own repeat and bounded-storage alternatives.

Numeric separators are source syntax and are removed when an integer literal
is printed into LLVM text. An underscore is valid only between two decimal
digits; an empty spelling and a leading, trailing, or consecutive underscore
are rejected before LLVM emission. Resolved integer call arguments are converted to the
declared parameter width before the call with signedness-aware extension or
truncation. Integer return literals have no SSA producer; the emitter prints
them directly using the declared return type instead of creating a conversion
from an undefined `%v` value.

Warning locations retain their originating module and survive exact frontend
and semantic incremental-cache reuse. Dedicated regression fixtures may assert
a warning; ordinary standard-library and release builds are expected to have
none. Mutable-use tracking is declaration- and lexical-scope-aware: mutations
in a function's final expression belong to declarations in its preceding
statement body, while a same-named declaration in another scope remains
independent.

Semantic body reuse restores module-scoped `Option` and `Result` constructor
type spellings as well as canonical binding shapes and resolved function calls.
This includes payload-free variants. Changing the executable call graph must
not make an unchanged, previously checked constructor unresolved when its body
is lowered for the first time after reuse.

This keeps the smallest program easy to read while avoiding hidden mutation
semantics before the memory and value model are decided.

## Function Inputs

The first function input is the fluent subject. Additional runtime inputs are
declared after it and supplied positionally in parentheses:

```sollang
square: Int -> Int {
    it * it
}

square n: Int -> Int {
    n * n
}

weighted value: Int, scale: Int, offset: Int -> Int {
    value * scale + offset
}

7 -> weighted(3, 2) => flowed
weighted(7, 3, 2) => direct
```

When the input name is omitted, the function body receives the value as `it`.
When the input name is supplied after the function name, the body receives the
value through that binding. This mirrors `start..end -> each { ... }` and
`start..end -> each item { ... }`. In a direct call every runtime input appears
inside the parentheses. In a fluent call the value on the left supplies the
first declared input, and the parenthesized arguments supply the remaining
inputs in declaration order.

Each input independently accepts the existing readonly, `mut`, or `move`
ownership mode. Visibility, async and native/intrinsic declaration metadata do
not change that mode. A compiler-materialized readonly input alias borrows its
argument; it is not a source binding that copies an owned value. Creating
that alias does not transfer the argument's cleanup obligation. Ownership
checks retain the alias's declaration provenance and validate actual source
bindings independently. Compile-time generic parameters remain in angle brackets and
are not counted as runtime inputs. Additional runtime arguments are statically
checked for count, type, ownership, and duplicate parameter names.
For a type containing owned storage, a readonly or `mut` input borrows the
caller's owner; its name does not authorize an ownership transfer. Passing that
borrow to a `move` input is a blocking error for fluent calls, direct calls,
and additional runtime arguments. An explicit `move` input or a local owned
binding can transfer ownership, subject to the existing affine checks.

`mut` is an input ownership mode, not an identifier suffix. Inside the callee,
a named mutable-borrow input is spelled with its bare declared name, and
`mut self` is spelled `self`. The `!` suffix remains on the caller's local
mutable owner expression supplied to that input. Thus an input declared
`values: mut [T; ~]` uses `values -> exchange(...)` in its body, while its call
site passes `values!`.

An ownership, lifetime, scope, or affine violation that can be proven from the
program is a blocking compile error. Diagnostics identify the offending owner
and give a source-level repair: transfer through `move`, retain a borrow, use a
consuming operation such as `take`, use the returned replacement owner, or make
an explicit copy when the type supports one. Reusing a value after a consuming
call never falls through to generated code where it could become a double drop,
use-after-free, or heap corruption. Conversely, malformed LLVM or invalid drop
state produced from valid ownership-correct source is a compiler-integrity
error, not a user-source error.
For every statically provable source error in this safety class, the compiler
diagnostic states both the violated contract and at least one concrete Sollang
repair form. A compiler-integrity error does not invent source advice: checked
emission stops and identifies the compiler boundary that failed.
Checked self-host emission applies blocking diagnostic S051 to every mutating
collection intrinsic whose receiver has no canonical writable owner. It guides
readonly source toward `name: mut Type`, `mut self`, or `=> name!`. If a
writable projected intrinsic has no implemented canonical member-storage path,
verification failure V002 stops emission without inventing source advice. This
separates a repairable source ownership error from a compiler-integrity defect
before invalid field storage or heap corruption.
Builtin console effects are ordered effects even when Typed IR materializes the
call as an expression. Checked emission accepts only the canonical ordinary or
materialized forms. Verification failure V003 stops before LLVM when a builtin
console symbol has any unsupported representation and directs compiler
maintainers to update the shared predicate plus entry-point, named-function,
and nested control-region consumers; valid user source is not rewritten to
compensate for an incomplete emitter.
Verification failure V004 runs after LLVM text generation but before `llvm-as`.
It lists direct `sollang_m*_s*` calls that have neither a definition nor a
declaration. This is an internal emitter reachability or closure defect; valid
user source is not rewritten to hide it.

A value-producing enum `when` arm may itself be a value-producing `if` or
`when`. The arm result is the nested control's merge value. Selecting a value
defined in only one branch is invalid lowering because it does not dominate the
arm result store; valid source is not required to rewrite the expression into a
temporary binding to compensate.

An indexed value passed to a readonly reference parameter preserves its
canonical addressable place from reference-argument preparation through call
writing. Re-canonicalizing the argument and selecting its loaded value is
invalid lowering because the call would no longer name the emitted indexed
place.

An invalid readonly reference argument reports a semantic error at the
argument expression's diagnostic location, with its source module and called
function name. Field and index expressions use the dot and opening bracket
locations respectively. A backend diagnostic comment or a raw byte offset
does not replace the source diagnostic.
A move or mutation that conflicts with a live readonly reference reports the
originating owner place and the live reference name at the mutation target or
consuming argument. Assignment diagnostics point to the destination owner name.

## Structured Async Functions

`async` is a function effect written immediately before the result type. Calling
an async function starts a child task and returns an affine `Task<T>` owner;
flowing that owner to `await` consumes it exactly once and produces `T`:

```sollang
square value: Int -> async Int {
    value * value
}

main {
    20 -> square => first
    22 -> square => second
    first -> await => a
    second -> await => b
}
```

When no concurrency is needed, the temporary task can be awaited directly in
the same left-to-right flow:

```sollang
6 -> square -> await => squared
```

Naming multiple task-producing calls starts concurrent children. Flowing a
call immediately into `await` expresses sequential suspension without an
otherwise unnecessary task binding.

Tasks are structured resources, not detached handles. Every task must finish
before its lexical scope exits. An explicit `await` chooses where its result is
needed; otherwise scope cleanup joins the task and discards the result. A task
cannot be awaited twice or used after `await`. `main` is the implicit root async
scope, while other functions must declare `async` before using `await`.
Consumption applies to the complete flow, so `pending -> await -> decode`
releases `pending` exactly once even though a later target transforms the
awaited value. Lexical cleanup must not join or release that task again.
A borrowed source used to create a later Task remains owned by its original
scope: awaiting that derived Task does not consume the earlier source.
Linear and tail awaits preserve the same per-suspension input and local-owner
state as awaits inside control flow, for both resume and cancellation.
Explicit `return` statements inside an `async` function are currently rejected
before their values are lowered; use the supported final-value or tail-await
form for its result.

The Windows x64 and Linux x64 runtimes represent every task with the same
two-pointer value while an owned task-control record stores its context,
resume/destroy entries, ready-queue link, lifecycle status, and resume state.
The heap context stores input and result slots specialized for their exact
types. Scalar values, immutable `Text`, and value-only structs/enums are
structurally sendable and need no annotation. Heap-owning arrays, dictionaries,
structs, enums, and boxes cross into an async worker only through a `move` input;
the task becomes their sole owner. Mutable borrows and borrowed views are rejected
because the caller could otherwise access the same storage while the worker runs.

A native opaque handle declared with `handle ... drop` may enter an async
function through a `move` input and leave it as an owned result. A struct that
contains such handles follows the same rule, including inside a `Result`
payload. The transfer gives the receiver sole responsibility for releasing
the handle. It grants no permission to share a borrowed handle across tasks.

The ordinary task-control record also stores the result address and completion
callback needed when a task's originating worker is no longer statically known.
On the native x64 targets its LLVM record occupies 160 bytes and the runtime
reserves 168 bytes for that control allocation. These are separate bounds.
When diagnostics are enabled, a typed view of the ordinary record and its
reserved eight-byte tail retains the producer's diagnostic-header pointer.
Copies, result payload projections, and coroutine spills preserve this pointer
through the Task owner; consumers must not reconstruct the header location
from a statically guessed worker, input type, or additional parameter layout.
Diagnostic tracking uses the same ordinary control layout; disabling diagnostics
emits no diagnostic session storage, calls, or allocations. The exact baseline
layout, reservation, and allocation audit are retained in
`scripts/contracts/async-task-observability.json`.

A Task owns its control and context even when its result is `Unit` or another
scalar. The compiler-owned `DiagnosticSession.track<T>` intrinsic requires
`T` to be a Task, consumes that exact owner, and returns the same Task type in
both the success and failure payloads. Scalars and owned containers are not
accepted as tracked tasks; rejected calls do not consume their input.
Invalid `await`, `cancel`, and `track` contracts report the operation's source
position and active module. A generic `track` rejection identifies the caller,
not the intrinsic's declaration. Checked CLI failures relay the complete
semantic diagnostic and remove diagnostic-only staging files before returning.

`Unit`, numeric,
`Bool`, `Text`, dynamic array/dictionary, struct, enum, and `box` results cross
the task boundary without erasing their type. Owned results transfer to the
awaiting scope; if a task leaves scope unawaited, cleanup joins it and drops the
result before freeing the context. If task startup fails before taking ownership
of its context, all moved inputs containing owned storage are dropped in declaration order before the context
is released and execution traps. The LLVM emitter calls the common
`sollang_task_start`, `sollang_task_join`, and `sollang_task_release`
runtime boundary. Both native targets now use one cooperative FIFO ready queue;
`await` pumps ready work until its affine target completes, and release invokes
the context destroy entry exactly once. There is no OS thread per task and Linux
does not require pthread linkage. Resume entries return `false` while pending
and `true` when complete. Tail await, sequential direct await bindings,
bindings nested in `if` or `when` branches, and bindings inside `while` bodies
lower to real state machines. The
parent stores its child task, transfers active path values into an exactly laid
out state-specific spill frame, returns to the scheduler, and reloads those
values on resume. Each recorded await or yield remains an observable scheduling
boundary. Reads of restored frame bindings, including immutable aggregate field
receivers, must execute in their consuming continuation; an immutable alias
shortcut cannot reuse a pre-suspension SSA load on a resume edge.
A function-entry state switch may target a resume label inside
the original structured branch CFG; branch joins use value or storage-pointer
phi nodes, so immutable values, mutable scalars, mutable owners, and other live
Tasks retain one coherent post-join representation. Straight-line planning
spills only later-referenced values; the first CFG implementation conservatively
spills all active branch bindings. Numeric/Boolean values and scalar-only
structs/enums can cross multiple state 0/1/2/... awaits; ordinary control flow
may execute after the final resume. The self-hosted grammar and IR recognize the
same nested sites, assign stable one-based states per async function, and export
typed `CoroutineFrameSlot` records for live binding symbols. A suspending
`while` creates explicit header phis for every loop-carried value or mutable
storage pointer. Its back-edge can therefore revisit the same numbered await
state on every iteration without replaying earlier iterations. Iterations may
also branch around an await; both the initial and resumed paths converge on the
same back-edge representation.
For sequential direct awaits, heap-owning and mutable values are now supported:
the spill frame temporarily becomes their unique owner, the source local is
removed before cleanup, and resume reconstructs one owner (plus a fresh mutable
slot when needed). Async containers are never stack-promoted because their
buffers must outlive a native resume invocation. The current state number
selects the exact active frame layout and cancel path; the pending-frame destroy
entry cancels the active child and drops initialized owners. The spill frame
also preserves which owned struct fields were moved before
suspension. Resume and cancellation drop only the remaining fields, while the
transferred fields keep their separate owners. `break`,
`continue`, and their compact guarded forms work inside suspending loops. Each
early edge drops body-local owners first, captures the surviving loop-carried
representation, and joins either the continue or exit phi. Consuming a required
outer owner on only one edge is rejected as inconsistent ownership.

A bare `yield` statement remains an explicit, effectful control-flow operation
through lowering. It cannot be discarded as an unresolved value expression or
reordered across other effects. It is an async-only cooperative suspension point. It
spills the same typed live state as `await`, records its numbered resume state,
returns pending, and lets the FIFO executor append the current Task behind
other ready work. It has no child Task. Cancellation while it is queued invokes
the state-specific destroy path, so CPU loops become cancelable exactly where
the programmer places `yield`. In contrast, `value -> yield` remains the
existing block-function value transfer. Bare `yield` is rejected in `main` and
ordinary synchronous functions because neither has a resumable Task frame.
For a `move` input, each suspension state records whether the original input
owner is still live; cancellation drops either that context owner or the owner
to which it was transferred, never both.

Time suspension uses the public non-negative `Duration` value type and the
affine `sleep: Duration -> async Unit` intrinsic. `milliseconds`, `seconds`,
`minutes`, and `hours` are fallible construction boundaries that reject a
negative input and unit-scaling overflow without losing the unit at the call
site:

```sollang
250 -> milliseconds -> sleep -> await
```

Integer literals are contextually checked as the constructor's `Long` input,
so the concise spelling keeps the full 64-bit range without an explicit cast.
Duration state is observed and transformed through instance methods.
`checkedAdd`, `checkedSub`, `checkedMultiply(UInt32)`, and
`checkedDivide(UInt32)` return typed errors for overflow, a negative result, or
a zero divisor; `absoluteDifference` always returns a non-negative value.
`MonotonicInstant` and `UtcInstant` likewise accept durations only through
checked instance addition/subtraction, and compute elapsed durations through
`later -> durationSince(earlier)`.

`UtcInstant.formatRfc3339(output: mut [UInt8; ~]) -> Result<Int, Error>`
writes exactly 24 UTF-8 bytes, `YYYY-MM-DDTHH:mm:ss.SSSZ`, to caller-owned
storage. It returns 24 without changing the buffer length or capacity. The
calendar is proleptic Gregorian with years 0001 through 9999; instants outside
Unix milliseconds -62135596800000 through 253402300799999 produce
`CalendarOutOfRange`. A buffer shorter than 24 bytes produces
`InsufficientOutput`. Validation precedes all writes, so either error preserves
the complete buffer. Bytes after the 24-byte result are untouched. Formatting
is pure: it does not allocate, read clocks, query locale/timezone settings, or
serialize monotonic readings. Negative epoch values retain floor-based day and
millisecond decomposition.

`UtcInstant.formatHttpDate(output: mut [UInt8; ~]) -> Result<Int, Error>` writes
the preferred date form of RFC 9110 section 5.6.7, for example
`Sun, 06 Nov 1994 08:49:37 GMT`, which always has 29 bytes. The milliseconds are
dropped, also before 1970. The range, the errors and the treatment of the buffer
are those of `formatRfc3339`, with 29 bytes as the smallest buffer.

The `std.time.ClockSource` trait has an associated `Reading` type and a
borrowed `now` method. A specialization uses the effects of its concrete
implementation. `ManualClock` and `MonotonicClock` produce `MonotonicInstant`.
`ManualWallClock`, `FixedClock`, and `WallClock` produce `UtcInstant`.
`OffsetClock` returns `Result<UtcInstant, Error>` so overflow remains visible.
Only `MonotonicClock`, `WallClock`, and `OffsetClock` require the `Clock`
effect. Generic code can constrain the reading type without allocating a
wrapper or weakening the effect bound.

Every `MonotonicInstant` carries its source identity. The system
`MonotonicClock` uses the reserved source zero; `manualClock(source,
ticksMillis)` requires a nonzero caller-selected identity. `durationSince`,
`Deadline.remaining`, and `Deadline.isDue` return `DifferentClock` before
comparing readings from distinct sources. `MonotonicClock.deadlineAfter` and
`ManualClock.deadlineAfter` bind a checked target instant to the same source;
remaining time reaches zero when due instead of becoming negative.

`FixedClock` is a pure injected UTC source. `OffsetClock` applies an explicit
signed millisecond offset to the system wall clock and reports `Overflow`
rather than wrapping. Neither value is a monotonic elapsed-time source. Clock
capabilities expose whole-millisecond `resolution`, bounded `maximumDelay`, and
a typed `SuspendPolicy`. The compiled Windows monotonic clock reports
`IncludesSystemSuspend`, Linux reports `ExcludesSystemSuspend`, and browser
builds report `Unspecified` instead of inventing host timing guarantees. Affine
periodic `Timer` values own an explicit cancellation token. `wait(move self)`
moves that owner into a real asynchronous Task and returns the next owner in a
`TimerTick`; no mutable borrow crosses suspension. `Burst` preserves overdue
ticks, `Skip` advances to the next aligned tick, and `Delay` schedules from the
observed wake time. `cancel(move self)` and `close(move self)` explicitly end an
idle schedule, while cancellation of an in-flight wait consumes its Task.
Browser targets reject this async surface rather than blocking. The
current-source self-host candidate executes `Duration.sleep`/`await` through an
affine Task and scheduler-owned timer queue. An ordinary async wrapper stores
its result at context offset zero and stores every primary and additional input
in later aligned slots; its worker reloads those values in source order before
calling the async body. Scalar inputs and an affine Dictionary input pass the
focused normal-completion contract. A standalone Windows or Linux native async
module emits the complete Task scheduler even when its source root contains no
stdlib runtime module. Captures, direct chained await with an affine additional
input, cancellation before the body first executes, and general state-machine
parity remain unfinished slices.
The direct scalar form `asyncCall() -> await -> println` consumes the awaited
result after joining and releasing its Task, with the same single-consumer
semantics as `asyncCall() -> await => result`.
A standalone `asyncCall() -> await` retains the await effect even when the
result is `Unit` and no binding consumes it. Its Task is joined and released
once before the next statement executes.

`sleep` registers its Task in the executor's deadline-ordered timer queue. It
does not allocate an OS thread and does not remain in the runnable queue. When
there is no ready work, the executor waits only until the nearest monotonic
deadline, then moves every due timer to the FIFO ready tail. A zero duration
completes immediately; a negative duration cannot be constructed. Canceling a sleeping Task unlinks it from the
timer queue and destroys its context exactly once. File-descriptor readiness,
task groups, closure-capture analysis, and failure propagation follow.

Postfix `?` inside an `async Result<T, E>` function completes the affine Task
with the fully constructed `Err(E)`. The internal readiness worker stores that
Result in the Task context and returns `true`; it never returns the enum through
the worker's Boolean readiness ABI. The managed Windows/Linux backend implements
this complete contract; the browser target rejects async functions. The
self-host LLVM candidate currently implements the canonical
`Duration.sleep`/`await` Task boundary plus aligned primary and additional
parameter transfer for ordinary async functions. Focused native execution
includes distinct scalar Tasks and affine Dictionary normal completion, and the
standalone scheduler executes on Windows and Linux. Captures, direct chained
await with an affine additional input, multiple suspension states, typed spills
and resume, fallible completion, cancellation ownership, and accumulated
Stage2/Stage3 remain required before claiming self-host parity. Synchronous
output equivalence alone is never async evidence.

## Local Functions

Functions may declare local helper functions before their final body expression:

```sollang
scale n: Int -> Int {
    double value: -> {
        value * 2
    }

    addBase value: Int -> {
        value + n
    }

    n -> double -> addBase
}
```

Local functions cannot be declared `public`.
Local functions use the same input naming rule as top-level functions. Their
names are visible only inside the containing function and functions nested below
it. They can read bindings from the containing function, such as `n` above.
Omitted primary input types are constrained by all calls in that lexical scope;
omitted return types are constrained by tail expressions and explicit returns.
All constraints must agree. Local functions lower to private LLVM functions
with stable local symbols and explicit capture parameters.
LLVM implementation bodies for Sollang declarations, including intrinsic
adapters, async factories and workers, and CPU dispatch bodies, use `internal`
linkage. Raw Arena helpers generated for a lexical owner are internal too.
Entry points and library ABI export wrappers retain their required external
linkage.
`Unit` is a value type in primary and additional inputs, forwarding, generic
specialization, and async inputs. Evaluate each Unit-producing expression once
before its consumer. LLVM value and parameter positions use an ignored `i8`
placeholder; source calls materialize `0`. Unit function results remain `void`.
Public library exports use the same byte parameter representation, accepting
any incoming byte as the single Unit value, and use `void` for Unit results.
An `await` yielding Unit may flow into a Unit input. Semantic analysis still
resolves and checks every following target; Unit alone does not end a flow.
Expression inference precedes expression-statement admission. An invalid read
of a consumed binding owns its statement's diagnostic; do not also report a
dependent statement-shape error. A successfully inferred non-Unit expression
still requires the permitted statement effect or an explicit result binding.
Stored field reads constrain an omitted signature through the receiver's
canonical declared field type, including nested fields and readonly receivers.
An inferred product receiver preserves its ordered field labels and positional
field names through nested reads before that shape is interned. A product value
constrains its enclosing product or function result only when its complete type
is available; a typed operand does not stand in for that pending value.
A method that calls an inferred private function is a consuming function scope;
it participates in the same unique-consumer rule as an ordinary function.

Ordinary array literals constrain an omitted input by their source-level array
contract, independently of their physical storage length. `[1]` and `[2, 3]`
both constrain the input to `[Int]`; `["text"]` instead supplies `[Text]` and
conflicts with that input. The inferred parameter contract must preserve this
distinction from the argument's fixed literal storage. Explicitly declared
fixed-array contracts retain their declared lengths.

An omitted result type follows the same source-level contract: an ordinary
array literal infers a readonly slice, not an implicit owning return type.
Inference cannot extend the lifetime of function-local backing storage.
Returning a runtime array literal, local array, or owned array call result as
a readonly slice is rejected during semantic analysis, including explicit
returns. Declare the owning array result, such as `[Int; 1]`, to transfer the
value. This adds no hidden allocation or ownership change. Ordinary integer
literal arrays whose elements are compile-time numeric literals may retain
immutable static backing; tail and explicit returns use the same rule.

A binding carries the type contract of its complete initializer. If that
initializer is not yet resolved, a nested element cannot provisionally supply
the binding's type or constrain an omitted parameter that reads the binding.
Canonical wrappers with the same complete source span preserve that value's
identity; genuinely nested expressions remain separate values.

When a `parallel` or `tryParallel` callback calls a local helper, every capture
reachable through that helper's transitive local call graph is part of the
callback capture set. A mutable binding is rejected even when the helper only
reads it, because the submitting scope still names mutable storage that worker
invocations could share. Immutable structurally sendable values remain legal
read-only captures. Recursive helper graphs terminate through a compiler
visited set and one unsafe binding produces one diagnostic per callback.
An ordinary nonlocal callee's own parameters and bindings are not captures of
the submitting callback. Storage created inside that callee belongs to that
worker invocation, including storage read by the callee's nested local helpers.

## Block Functions

Sollang models executable blocks as values passed to block functions at the
semantic layer:

```sollang
1..9 -> each i {
    n * i => value
    "$n x $i = $value" -> println
}
```

`each`, `repeat`, and `fold` are built-in block-function targets. User-defined
block functions and typed result roles use the same grammar and ownership
rules. For `each`, the range expression flows into `each`, the optional
identifier names the block input for each invocation, and the brace body is the
executable block argument. For `repeat`, an integer count flows into `repeat` and
the block receives repeat numbers from `1` through that count:

```sollang
3 -> repeat turn {
    "repeat turn $turn" -> println
}
```

Because the code block is the argument, these forms are written
`-> each i { ... }` and `-> repeat turn { ... }`, not `-> each() { ... }` or
`-> repeat() { ... }`.

A result-producing block call can continue through ordinary flow targets and
subsequent block calls. Each stage consumes the preceding stage once, in source
order. A trailing `=> name` binds the final stage result in the enclosing lexical
scope; it does not name an earlier callback result. Ordinary terminal calls use
the same binding, assignment, ownership and diagnostic rules as other flows.
A transient callback result can flow directly into an immediate sink. Storing
deferred interpolation still requires explicit arena materialization.

Users can define block functions with a typed `block` parameter. Its type is a
full `TypeAnnotation`, so generic and composite capabilities such as `[T; ~]`
are legal. The block-function body calls the passed executable block with
`value -> yield`:

```sollang
runTimes count: Int -> Unit block turn: Int {
    1..count -> each turn {
        turn -> yield
    }
}

main {
    3 -> runTimes step {
        "custom block step $step" -> println
    }
}
```

`value -> yield` evaluates its inputs in the producer scope before binding the
callback's roles in the caller scope and executing its body in source order.
Source positions in the producer and caller files cannot reorder these phases.

Nested function and stream invocations in a callback retain their lexical
inputs and execute under the enclosing control path. Inlining across modules
must preserve their bodies and must not omit or duplicate their effects.
Each concrete loop invocation owns its item bindings. Cloned invocations of
the same declaration retain separate bindings; nested bodies may capture the
enclosing loop's item without rebinding it to the inner loop.
An unmaterialized block declaration expands at its call sites without a
standalone function body. Cached and uncached compilation select the same
set of emitted function bodies.

The producer retains its lexical local-owner scope across inlining and `yield`.
Returning a producer-local owned value follows the declared result contract;
lowering must preserve its distinction from an outer borrowed owner.

The compiler is not required to lower this as a runtime closure. For built-in
block functions such as `each`, the backend may specialize the call at compile
time. The current LLVM backends lower `each` directly to basic blocks with an
SSA phi value for the item binding, with no heap allocation, function pointer,
closure object, or dynamic block dispatch.

An intrinsic `parallel` or `tryParallel` call evaluates its source once before
entering the callback. A direct worker specialization can transport explicit
additional arguments only when they name values outside the input role. These
exact lexical reads and their ABI preparation precede the capture-environment
stores or a sequential direct-call loop. General callback argument expressions
remain part of each callback invocation.
Its input role has the source element type and denotes
the current element even when referenced only inside interpolation. Nested
callbacks preserve the lexical owner of each role. Ordinary user declarations
with the same spelling retain their declared input and callback contracts.
Binding the canonical intrinsic declaration does not turn its callback into
an ordinary value argument: later call normalization preserves the separate
source and callback operands, including inside conditional regions.
Each intrinsic callback invocation retains its own concrete generic binding.
Materializing a user-defined block call must not replace or discard bindings
belonging to intrinsic callback declarations.

A result-producing `parallel` or `tryParallel` call derives its result element
from the concrete terminal producer in the callback body. A direct resolved
call is a producer even when it is the only direct child of the callback. The
callback body wrapper and a value-control owner are transparent regions; their
provisional type must not create an additional array or `Result` specialization.

For `parallel`, `tryParallel`, and `parallel branch`, lowering checks each
nullable heap allocation it emits for result storage, callback-result storage,
initialization flags, or output-sink descriptor arrays. Checks precede
initialization, publication, or worker scheduling. A null allocation reports the
enclosing source function identity followed by `allocation_failed` and traps.
`tryParallel` does not convert allocation failure into a callback `Err` result.

When one `tryParallel` branch fails, the runtime still cancels and joins the
remaining work before destroying results. Every initialized result payload that
completed but was not selected is destroyed exactly once according to the
payload's actual ownership representation. In particular, a `SourceText`
payload with borrowed storage performs no terminal cleanup, heap storage is
freed, and mapped storage is unmapped through the target runtime. Lowering must
delegate the intact `SourceText` aggregate to that representation-aware cleanup;
extracting its owner pointer and treating every non-array payload as heap
storage is invalid.

`SourceText` is admitted as a direct payload of the top-level `Result` returned by
a `tryParallel` callback. The callback moves its intact representation into the
joined result slot; no worker or submitting scope may retain a second owner.
Collection occurs only after the structured join and follows the
representation-aware rule above. Plain `parallel` results and nested carriers
such as arrays, `Option`, or another `Result` remain rejected until their
recursive worker-side cleanup is implemented.

Normal drop lowering may elide `SourceText` cleanup only when the complete value
is proven to come directly from a borrowing intrinsic, possibly through
immutable binding/read aliases that preserve the same representation. Mutable
storage, control merges, tap values, parameters, aggregate fields, opaque calls,
and owned producers retain representation-aware runtime cleanup. This proof is
fail-closed: an unknown or cyclic provenance path is never treated as borrowed.

## Static Trait Method Contracts

Structural enum constructor type syntax such as `Option<T>` and `Result<T, E>`
is resolved in the active generic owner environment before consulting global
aliases. Constructor admission and owned-payload transfer use the same type
resolution, so abstract or sibling-owner aliases cannot replace the concrete
payload contract during specialization or semantic reuse.

An `impl` is a declaration independently of its methods. An empty marker-trait
implementation and an implementation containing only associated-type bindings
remain available to generic trait and associated-type equality constraints.
Unknown traits, unknown or missing associated bindings, incompatible bindings
and missing required methods are checked even when an impl has no methods.
A missing required method is diagnosed at the `trait` keyword in the trait's
defining module, including a public trait imported by another module.
Method bindings read the same resolved implementation catalog; no synthetic
method is introduced to represent an empty implementation.
Concrete associated types are registered after trait definitions and before
function signatures. Source interfaces and semantic declaration fingerprints
include trait/owner/associated-type implementation facts, so changing a binding
invalidates affected cached work even when no function or type layout changes.

A trait method declares `self`, optionally preceded by `mut` or `move`, then
zero or more comma-separated named inputs before its result type:

```sollang
trait Reader {
    readInto: mut self, output: mut [UInt8; ~] -> Int
}
```

Each implementation must provide the declared method with the same receiver
ownership, additional-input count, positional input ownership and types, and
result type. The receiver is separate from the additional-input sequence.
Signature mismatches are semantic errors, including for implementations that
have not been called; they must not reach LLVM call or wrapper emission.
An implementation cannot add a method absent from its trait. Concrete methods
are validated in source order before missing required methods are reported.
An unknown method or signature mismatch points to the implementation method;
a missing method points to the trait declaration. Completeness is checked for
the canonical trait and receiver pair across its implementation blocks.

A qualified call `receiver -> Reader.readInto(output)` supplies the receiver
once and the remaining inputs in declaration order. Generic functions may
preserve mutable receiver and buffer borrows with the same explicit signature:

```sollang
read<T> reader: mut T, output: mut [UInt8; ~] -> Int where T: Reader {
    reader -> Reader.readInto(output)
}
```

Associated type bindings participate in signature comparison inside composite
input and result annotations. With `type Item = Int`, `[Item; ~]`, `[Item; 2]`,
and `{Text: Item}` resolve to `[Int; ~]`, `[Int; 2]`, and `{Text: Int}`.
Substitution preserves the container kind and fixed length. A differing element
type or fixed/growable shape is not a matching implementation signature.
The same substitution applies to an associated type inside the result storage.
A generic constraint such as `C: Comparison, C.Item == T` ties the method's
associated item type to the caller's type argument.

Static dispatch identifies the requested trait by its declaring module and
symbol, including an explicit import alias. A same-named trait in another
module does not supply a matching implementation. The Windows native path
supports the additional-input, generic mutable-buffer, imported trait identity,
and composite associated-type forms described here. This target boundary does
not imply Linux/WASM closure or support for every recursive generic type shape.

## Dynamic Trait Objects

Static trait dispatch remains the default. Runtime polymorphism is explicit:

```sollang
Cat { value: 1 } -> dyn<Speak> => speaker!
speaker! -> Speak.sound => value
```

Namespaced trait declarations retain one canonical qualified name in dynamic
type metadata and stable identities. Both the short trait qualifier and its
canonical qualified name select the same dynamic dispatch target.
Explicit and default import aliases expand their first path segment before
trait lookup. They select the imported canonical declaration and do not create
another dyn trait identity.
The conversion result is the canonical dyn value type. Binding and reading that
result preserves the dyn type; the trait named by its type argument remains a
constraint identity rather than the runtime value type.

`dyn<Trait>` is an affine two-pointer value containing an erased data pointer
and a vtable pointer. Slot 0 is the erased drop function. Subsequent slots are
trait methods in declaration order. Conversion allocates storage for the
concrete value and selects its concrete implementation table; dispatch loads
the requested slot and calls it indirectly. Scope cleanup calls slot 0 exactly
once. Reachable conversions of the same canonical trait and concrete type
share one implementation table and its wrappers. Different trait or concrete
type identities retain separate tables; unreachable conversions do not select
a table.

Conversion checks the nullable payload allocation before storing the concrete
value or publishing the two-pointer object. Failure reports the enclosing
source function identity followed by `allocation_failed` and traps, using the
same checked-allocation decision in entry and ordinary function bodies.

Table keys and emitted table symbols derive from the committed dyn trait and
concrete type identities. Distinct qualified trait names remain distinct even
when replacing namespace separators with underscores would give the same text.

The implemented dyn-compatible subset requires a trait without associated
types and synchronous, capture-free methods with readonly `self`, no additional
arguments, and an `Int` result. Concrete values with nested owned storage are
rejected until conversion has an explicit recursive move-transfer contract.
These restrictions are diagnostics, not implicit fallback to static dispatch.
In particular, a valid static implementation does not make an additional-input
trait dyn-compatible. Trait conversion checks the declared additional inputs,
receiver ownership, result type, and associated type declarations before
emitting an erased wrapper or vtable.

## Standard Library Imports And Aliases

The current standard library implements the `sys.io` module in Sollang:

```sollang
namespace sys.io

import sys.runtime as rt

public print value: Text -> Unit {
    value -> rt.print
}

public println value: Text -> Unit {
    value -> rt.println
}

public readInt prompt: Text -> Int {
    prompt -> rt.readInt
}
```

The lower `sys.runtime` functions are intrinsic declarations owned by the
standard library:

```sollang
namespace sys.runtime

public print value: Text -> Unit = intrinsic
public println value: Text -> Unit = intrinsic
public readInt prompt: Text -> Int = intrinsic
public eprint value: Text -> Unit = intrinsic
public eprintln value: Text -> Unit = intrinsic
```

`eprint` writes the supplied Text bytes to standard error without a trailing
newline. `eprintln` appends the platform line ending. Both require Text and the
Console effect; neither changes the selected output stream or line policy as a
fallback.

The WebAssembly browser target sends these bytes to the host error writer and
uses a line feed for the line ending. The normal console writer remains a
separate host import.

The compiler loads the standard library before user code and globally imports
the public `sys.io` functions:

```text
sys.io.print
sys.io.println
sys.io.readInt
```

The short names are aliases:

```text
print   -> sys.io.print
println -> sys.io.println
readInt -> sys.io.readInt
```

On Windows, ordinary stdout uses a shared 1 MiB buffer, including writes
through a source function's explicit runtime context. A full buffer flushes
before another write would exceed its capacity; larger individual writes use
the checked direct path. A console newline and normal process completion flush
pending output. A fatal allocation trap does not flush pending stdout.
Explicit handles remain authoritative, and tagged parallel output stays in its
item-owned sink. Flushing the shared buffer is serialized; an OS write failure
retains the fatal failure behavior.

The legacy `readInt` prompt operation reads at most 64 input bytes, accepts
ASCII decimal digits surrounded only by space, tab, CR, or LF, and narrows the
parsed value to the legacy `Int` result. A sign, a non-whitespace suffix, empty
input, or an input error terminates the process with status 1 after flushing
the prompt. The Windows C# and self-host implementations use the same reader
and parser template; this operation does not depend on the CRT `getchar` API.

### TCP, UDP, and QUIC

`std.net.socket` is the portable public socket module for `windows-x64` and
`linux-x64`. It defines affine `TcpListener`, `TcpStream`, and `UdpSocket`
values, consumes the allocation-free `std.net.Endpoint.V4`/`.V6` enum, structured
`SocketError { kind, code }`, TCP `listen`/`connect`/`accept`/`send`/`receive`
and `shutdown`, and UDP `bind`/`sendTo`/`receiveFrom`/`receiveFromInto`.
`localPort` is available
on every socket owner, including a TCP listener bound to port zero. Stateful operations are
inherent methods on their owning value and are normally called with Sollang's
pipeline syntax. Every operation
that can access the network declares `uses Network` and returns `Result`.

`TcpStream.shutdown(direction)` keeps the stream owner alive and disables only
`ShutdownDirection.Receive`, `.Send`, or `.Both`; call `close: move self` to
release it. The three direction tags map directly to the portable native
shutdown ABI, so selecting a direction adds no allocation or wrapper dispatch.

`TcpStream.setNoDelay(enabled)` changes `TCP_NODELAY` on the live connection and
`TcpStream.noDelay` observes the kernel value. Both keep the affine owner alive,
return `Result`, and lower directly to one native socket-option call. The public
API intentionally exposes the portable policy name rather than native option
levels or numbers, and it does not allocate or cache a second copy of the state.

A `TcpListener`, `TcpStream`, or `UdpSocket` accepts
`pollUntil(mode, deadline)` for a single readiness wait.
`Reactor.waitIntoUntil(events, deadline)` uses the same conversion.
Both require `Network` and `Clock`. They sample the system monotonic clock once
and pass the remaining whole milliseconds to the readiness operation.
An expired deadline requests a nonblocking poll. A different clock or more
than 2,147,483,647 remaining milliseconds yields `InvalidArgument` before
the host wait. Neither operation changes the stream's socket options.

A wait for `PollMode.Write` ends when the kernel takes at least one more octet, or
when the connection has failed, so that the next call reports the error. A peer
that has closed only its own direction does not end the wait, because octets can
still be sent to it. A wait of at most 100 milliseconds ends within about two
milliseconds of its limit on Windows too, where the usual timer has steps of 15.6
milliseconds.

`std.net.quic.Endpoint.pollReadUntil(deadline)` reports endpoint readiness.
A queued datagram satisfies the request immediately after a clock identity
check. An empty queue delegates to the UDP socket. The check leaves the
datagram queued and makes no guarantee about any particular stream.

`TcpStream.setReadTimeout(timeout)` and `setWriteTimeout(timeout)` configure
synchronous relative I/O timeouts on the live stream. Their argument is
`Option<std.time.Duration>`: `Some(duration)` requires a positive duration and
`None` clears the option. `readTimeout` and `writeTimeout` return
`Result<Option<std.time.Duration>, SocketError>`, where `None` means blocking
behavior. A queried value can be rounded upward to the target kernel's timer
granularity. Windows holds the limit in 32 bits, so a longer one becomes the largest
that fits, 4,294,967,295 milliseconds or about 49.7 days. These operations are non-consuming, allocate no wrapper, and map
directly to `SO_RCVTIMEO`/`SO_SNDTIMEO`; they do not define asynchronous or
absolute-deadline semantics.

`UdpSocket.setReceiveBuffer(bytes)` asks the kernel for room for that many octets of
datagrams that wait for the program. The kernel can give less: Linux limits the value
to `net.core.rmem_max` and counts its own overhead. A program that serves many peers
with one socket needs it, because datagrams that find no room are lost without a sign.
`UdpSocket.setDontFragment(enabled)` decides whether datagrams for IPv4 carry the
Don't Fragment bit and whether the host may divide datagrams of either IP version. A
datagram that is larger than the way allows is then lost, or `sendTo` reports a
`SocketError`. Both are non-consuming, return `Result<Unit, SocketError>`, and lower to
native option calls without a wrapper allocation.

`TcpStream.setKeepAlive(enabled)` and `keepAlive` configure and observe the live
kernel keep-alive switch. `TcpStream.setLinger(timeout)` accepts
`Option<std.time.Duration>`: `None` disables linger and `Some(duration)` requires
a positive value rounded upward to the target kernel's whole-second unit.
`linger` returns the effective `Option<Duration>`. All four are non-consuming
instance methods with direct native lowering and no wrapper allocation, cached
state, or function-name-based code generation.

`TcpStream.receive(maxBytes)` allocates and returns an owned byte array for
convenience. `TcpStream.receiveInto(buffer!)` is the reusable-buffer path:
`buffer` is a mutable growable `[UInt8; ~]`, its current capacity bounds the
single native receive, and success replaces its logical length with the number
of bytes received. The operation writes directly into existing storage and
returns that same count. Failure leaves the prior logical length unchanged.
Intrinsic lowering loads the buffer pointer and capacity from the mutable-owner
ABI and calls the platform receive primitive without a wrapper, allocation, or
payload copy.

`TcpStream.peekInto(buffer!)` uses the same caller-owned buffer contract without
consuming queued stream bytes. Each successful call replaces the buffer length
with the observed count; failure preserves its prior length. It is a distinct
typed intrinsic that lowers directly to the platform receive primitive with the
peek flag, without allocation, copying, a wrapper call, or function-name-based
code generation. Multiple peeks before `receiveInto` observe the same queued
bytes; the following `receiveInto` consumes them.

`UdpSocket.receiveFrom(maxBytes)` allocates and returns an owned `Datagram` for
convenience. `UdpSocket.receiveFromInto(buffer!)` receives directly into the
capacity of a mutable growable byte buffer and returns
`DatagramReceipt { source, count }`; payload ownership remains with the caller.
Success replaces the buffer's logical length with `count`, while failure leaves
the prior length unchanged. Lowering calls `recvfrom` through the same fixed
stack endpoint descriptor as the allocating path, with no payload allocation,
copy, wrapper call, text conversion, or DNS lookup.

The completion-reactor foundation separates reusable operation ownership from
the existing synchronous readiness `Reactor`. `CompletionReactorOptions`
fixes registration, pending-operation, and completion-batch capacities before
any network effect or native allocation; each value is in `1..1024`, with
`completionBatch <= pendingOperations <= registrations`. Its `validate` method
returns `InvalidArgument` without changing external state. `operationSlot`
consumes a caller-owned growable byte buffer into an affine `OperationSlot` in
the `Vacant` state. The slot exposes its application key, direction, state,
exact byte length, optional terminal transfer count, and optional error through
instance methods, so an absent result is distinct from a real zero-byte completion;
consuming `intoBytes` returns the original buffer without a payload copy.
Native identity and state-transition fields remain private. The public
`completionReactor` constructor creates one affine reactor with bounded,
preallocated registration, pending-operation, and completion storage.
`CompletionReactor.registerStream` consumes both the reactor and `TcpStream`;
success retains the exact stream owner in the reactor, while duplicate,
capacity, or native-table validation failure returns the exact reactor and stream owners in
`SocketRegistrationFailure`. Registration itself only updates the bounded
owner table. It deliberately postpones IOCP association on Windows and
nonblocking plus epoll registration on Linux until the first submission, so an
unsubmitted registration can be removed and returned as an independently
usable `TcpStream`. Once submitted or associated, `removeStream` rejects the
transition and retains reactor authority. Linux epoll payloads use tagged native
registration identities rather than reserving any user `UInt64` key; the key is
resolved from the owner table. `submit` returns either an immediate completion
or a pending reactor owner. `dequeue` and `dequeueTerminal` move that owner into
an affine Task which parks without polling until the platform completion source
wakes it. The final selected intrinsic declaration determines its Task-producing
identity, including after cross-fragment receiver or generic call resolution.
Both await/cancel validation and runtime emission use that same identity; an
earlier provisional call opcode cannot override the selected declaration. On Linux, one dedicated waiter owns the blocking `epoll_wait`; a
direction-specific `EPOLLONESHOT` registration retries every eligible retained
operation for that registration. Multiple operations may share a registration.
After the bounded scan, the registration rearms the union of directions still
pending; `EAGAIN` leaves that operation pending and does not prevent later
operations from progressing. A reactor-local mutex serializes table changes and
terminal publication, but is never held across `epoll_wait`, Task waiting, or
waiter joining. Per-call nonblocking socket operations keep those critical
sections bounded. Each operation publishes one terminal record before scheduling
the parked Task. A native rearm failure after pending publication completes the
retained operations with that native error and preserves their buffer ownership
until dequeue or shutdown. Error and hangup readiness also retry the operation to obtain
its native error or EOF. A peer write failure returns `SocketError` without
terminating the process. The dequeue transfers the exact retained buffer back into the
slot without copying. Canceling a parked completion Task consumes the Task, requests native
cancellation for every active operation, and leaves the task control and retained
owners alive until one terminal completion wins. The completion drain then joins
the waiter and releases each retained slot, stream, descriptor, context, and
reactor allocation exactly once. The existing `Reactor.waitInto` remains the
separate bounded `WSAPoll`/`poll` readiness operation.

On `wasm32-browser`, the completion reactor capability diagnostic identifies
asynchronous socket completion and directs callers to a host-provided network
adapter.

The managed completion-reactor acceptance matrix covers 22 contract cases with
24 probes across Windows, Linux, browser rejection, and cross-target ownership,
allocation, copy, cancellation, and shutdown invariants. Passing that focused
matrix does not by itself authorize replacing the readiness reactor: formal
self-host Stage2/Stage3 execution and the throughput/peak-memory comparison
remain separate promotion requirements.

Programs flatten sequential failure with postfix `?`:

```sollang
sendPing endpoint: net.Endpoint, timeout: time.Duration -> Result<Bool, socket.SocketError> uses Network {
    endpoint -> connect? => connection
    connection -> sendText("ping")? => count
    connection -> setNoDelay(true)?
    connection -> noDelay? => lowLatency
    connection -> setReadTimeout(Option<time.Duration>.Some(timeout))?
    connection -> readTimeout? => observedTimeout
    observedTimeout -> when {
        Option<time.Duration>.Some(_) { true }
        Option<time.Duration>.None { false }
    } => hasTimeout
    connection -> shutdown(socket.ShutdownDirection.Both)?
    connection -> close
    Result<Bool, socket.SocketError>.Ok(count == UIntSize(4) and lowLatency and hasTimeout)
}
```

This is the standard alternative to nesting a `when` for every operation. A
`when` remains appropriate at a boundary that renders, retries, translates, or
otherwise recovers from the final error.

`std.net.quic` provides affine `Identity`, `Endpoint`, `Connection`, and `BiStream`
values; generated identities, explicit peer-certificate pinning, bidirectional
streams, and unreliable datagrams; and the same flat `Result`/`?` contract.
Its peer representation is the shared `std.net.Endpoint`. User code normally
constructs loopback and wildcard values with `quic.loopback(port)` and
`quic.anyAddress(port)`. Arbitrary numeric IPv4 text uses the strict,
DNS-free parser `quic.ipv4(address, port) -> Result<Endpoint, QuicError>`:

```sollang
quic.loopback(44_434) => local
quic.ipv4("192.0.2.42", 44_434)? => peer
quic.generateIdentity()? => identity
quic.bind(local)? => endpoint!
endpoint! -> listen(identity)? => listener!
```

`std.net` also defines allocation-free numeric IPv6 values. `Ipv6Address`
stores eight 16-bit groups, while `Ipv6Endpoint` keeps `port`, `flowInfo`, and
`scopeId` explicit. `std.net.Endpoint` is the common `V4`/`V6` value enum.
`std.net.ipv6(text, port)` and `ipv6Scoped(text, port, scopeId)` are pure,
fallible parsers: they accept hexadecimal groups, one `::` compression and the
IPv4 form of the last 32 bits (RFC 4291 section 2.2) but perform no DNS lookup.
IPv4 text has four decimal numbers from 0 to 255 without leading zeros. Each digit
is checked, so a number of any length is an error and never another address. URI
brackets are not address bytes, and interface zones
are endpoint scope metadata rather than part of `Ipv6Address`. Native socket
listen, connect, UDP bind, and UDP send lower the common enum to a fixed 32-byte
stack descriptor and support both address families without text conversion.
UDP receive publishes `Datagram.source: Endpoint` through the inverse fixed
descriptor path, with no address string or second heap allocation. The public
QUIC bind/connect and connection peer state preserve the same enum. The signed
P2P peer-record encoding remains IPv4-specific and is not a dual-stack
discovery contract.

`std.net.dns.Resolver` is the explicit system-name-resolution boundary. A
resolver value carries `AddressFamily`, `maxResults`, and `maxHostBytes`; its
`resolver -> lookup(host, port)` method declares `uses Network` and returns an
owned ordered `[std.net.Endpoint; ~]`. The runtime preserves system resolver
order, removes exact duplicate numeric endpoints without reordering, attaches
the requested numeric port, and returns `ResultLimitExceeded` instead of
silently truncating. The foundation accepts ASCII DNS presentation names only,
rejects numeric literals so callers use the pure IPv4/IPv6 parsers, and does
not silently apply IDNA, service-name lookup, timeout, retry, or address-family
preference policy. It may block in the system resolver. `wasm32-browser`
requires an explicit host-provided resolver and fails compilation otherwise.

Direct `{ a, b, c, d, port }` literals expose the storage representation and
are not the preferred application surface. Empty components, non-decimal
components, and octets above 255 are rejected before network access.
`quic.bind(local)` creates the affine transport owner. One `Endpoint` owns one
UDP socket, the connection-ID route table, and a bounded pending-datagram queue.
`endpoint! -> listen(identity)` transfers the server identity into a reusable
`Listener`; `listener! -> accept(endpoint!)` returns an independent affine
`Connection` and may be called repeatedly. Closing the Listener stops only
future accepts. Accepted Connections remain usable until each is explicitly
closed, and closing a Connection unregisters only its route. Closing Endpoint
finally releases the shared transport.

`ConnectionOptions` is an inline pre-construction policy value. Its
`maxInboundBidirectionalStreams` is the initial cumulative RFC 9000 stream
credit. `pendingInboundBidirectionalStreams`, `pendingApplicationFrames`, and
`pendingApplicationBytes` independently bound local decoded state awaiting the
application. Nested `ReceiveWindowSizes` carries the connection-wide and the
locally/remotely initiated bidirectional stream receive credits. Explicit
server policy uses `endpoint! -> listenWith(identity, options)`; explicit client
policy uses `endpoint! -> connectWith(peer, certificate, options)`. The shorter
`listen` and `connect` forms apply reviewed defaults. All limits are validated
before listener mutation, random generation, or network access, and are stored
as direct scalar fields without a wrapper or dynamic dispatch. Receive windows
may be any QUIC variable-length integer through `2^62 - 1`; they do not inherit
MsQuic's power-of-two restriction.

Local pending-queue exhaustion returns `QueueLimitExceeded` with the exact
active limit. It is distinct from a peer's `FLOW_CONTROL_ERROR`,
`STREAM_LIMIT_ERROR`, or malformed transport parameter. STREAM admission checks
frame and byte capacity, computes the next connection-flow state, and validates
the peer identity before committing any identity, flow, queue, or byte-count
mutation. A rejected frame therefore leaves all prior queued streams intact.

Connection and stream operations receive `mut Endpoint` explicitly so the hot
path uses direct static calls without an implicit parent object, wrapper
allocation, or hidden copy. An Endpoint issues eight-byte connection IDs and
routes by them as scalar keys. A peer may use any source connection ID from zero
to twenty bytes, so `Connection.remoteConnectionId` and
`Connection.originalDestinationConnectionId` are owned byte arrays. A client's
first destination ID is compared in full.

The network cannot make an unrelated call fail. An Endpoint drops a datagram
that is malformed, truncated, or addressed to no live Connection, an Initial in
a datagram below 1,200 bytes, and an Initial whose destination ID is below eight
bytes. A Connection drops a packet that fails authentication, in every
encryption level, and keeps its keys and packet numbers unchanged. Initial keys
follow from public packet fields, so opening an Initial does not identify its
sender: `accept` drops a client Initial with unusable contents or an unreachable
reply address and keeps waiting, and a connecting client drops a server Initial
that holds neither a usable ServerHello nor CONNECTION_CLOSE. PADDING, PING and
ACK may surround either. A failure inside an
authenticated Handshake or 1-RTT packet still ends the operation with its typed
error. A socket error that reports an ICMP response to an earlier send is
ignored, except on an Endpoint that does not listen and has exactly one live
Connection, where only that peer can have caused it. Whether the platform
reports an unreachable peer at all depends on the platform. `connect` on an idle
Endpoint first discards what earlier Connections left in the socket. Datagrams for other
Connections wait in a queue of `maxPendingPackets`; one live Connection may hold
half of it and all unopened Initials together the same amount, and a datagram
above its share is dropped. `Endpoint.droppedPackets` counts all of these for
diagnosis. Closing the Listener drops its queued Initials. Waiting for
application data first completes a pending handshake, so a server may open a
stream before it accepts one.

Protocol state, TLS 1.3, packet protection, loss
recovery, flow control, streams, and datagrams are pure reachable Sollang
standard-library modules. The completed native path does not require a Rust
crate, `sollang_quic.dll`, or `libsollang_quic.so`; the obsolete adapter and its
packaging/linker paths have been removed. Browser WASM does not silently emulate
native networking capabilities.

Public library APIs follow an instance-first rule. If an operation has a
natural state, owner, or domain-value receiver, it is declared in `impl` and
called as `value -> method(arguments)`. Dot calls remain equivalent syntax.
Module functions are reserved for construction, parsing before a receiver
exists, and genuinely process-global boundaries. This is a zero-cost rule:
intrinsic methods lower directly to the same runtime primitive, and ordinary
method migration may not add an O0 wrapper frame, allocation, branch, or copy.
Consuming `close: move self` ends an affine resource immediately; otherwise
scope exit performs the same exactly-once drop.

The reviewed top-level `stdlib/std` exceptions are a machine-checked contract.
Every exception is classified as a factory, receiver-less parser, generic flow
adapter, pure constant, or explicit migration debt. Adding an unclassified
global or retaining a stale exception after an instance migration fails
`scripts/verify-stdlib-instance-policy.ps1`.
The same gate permits the `std.path.fromText`, `std.path.fromBytes` and `std.path.components` factories and the
`std.path.nativeStyle` raw boundary as public globals. Path operations are
instance methods; new migration-debt globals are not permitted. Fixed-width
crypto bit operations are qualified `UInt32` or `UInt64` instance methods, and
QUIC packet-threshold and congestion-window arithmetic are qualified `UInt64`
instance methods. Their scalar receivers add no owner, allocation, copy, or
compatibility wrapper.
The `std.crypto.field25519` arithmetic methods borrow sixteen-limb
`[UInt64]` views. Replacement and normalization mutate the caller's
`[UInt64; 16]` receiver in place. Construction and byte decoding remain
module functions.
TLS 1.3 label expansion, key derivation, and traffic-secret updates borrow the
secret as a `[UInt8]` receiver. Returned key material uses fixed-array storage.
QUIC traffic-secret callers use the same update method through
`std.crypto.tls13_keys`.
`std.crypto.bits` defines XOR, AND and powers of two on `UInt32` and `UInt64` in
arithmetic, because the language has no bitwise operators. Both compilers emit
one machine instruction for `xor`, `and`, `xor64` and `and64` and a shift for
`powerOfTwo` and `powerOfTwo64`, on every target. The results equal the library
definitions, including zero for a power beyond the word. The duration of these
calls does not depend on their operands. A function with the same name in another
module is not affected.
`shiftRight`, `rotateRight` and their 64-bit forms are ordinary library code. A
shift by the word size or more gives zero, and a rotation takes its count modulo
the word size. Their steps depend on the count but not on the value, so a secret
must not be used as the count.
`std.net.tls.record` is the pure TLS 1.3 record-protection layer, not a
TLS connection API. `protection(suite, secret)` creates one direction from
a traffic secret of exactly the negotiated hash length. The supported suites
are AES-128-GCM/SHA-256, AES-256-GCM/SHA-384, and
ChaCha20-Poly1305/SHA-256. `seal(type, content)` emits a full TLSCiphertext
record with at most 16,384 content bytes. `open(header, payload)` authenticates
the five-byte header and its declared ciphertext payload before returning
owned content with padding removed. Both operations return TLS alert
descriptions on error. The version in the header has no other meaning than its
part in the authentication. Use independent instances for read and write, treat
record errors as fatal to the connection, and consume the old instance via
`update()` to derive the next traffic secret and reset the record sequence.
`rekey()` performs the same change in place on a mutable instance.
Each instance limits its key to 2^24 records.
`std.net.tls.keys` derives TLS 1.3 traffic secrets for non-PSK handshakes
using SHA-256 or SHA-384 as selected by the cipher suite. A 32-byte
X25519 or P-256 shared secret and the transcript hash through ServerHello
produce the two handshake traffic secrets. `finished` derives the verify
data from the current transcript hash and the sender's handshake traffic
secret. `verifyFinished` checks that the received body has the negotiated
hash length and compares every byte against the derived data before
reporting a mismatch. For HelloRetryRequest, `retryMessageHash` hashes
the entire first ClientHello handshake message (including its handshake
header but not any record header) and returns the synthetic `message_hash`
handshake message that replaces it at the start of the transcript.
`HandshakeSecrets.application` consumes the handshake state and
derives the two application traffic secrets from the transcript hash through
server Finished. Hash and traffic-secret lengths must match the suite.
`std.net.tls.auth` encodes and decodes CertificateVerify bodies without
the handshake header. It preserves the signature scheme code and requires
an exactly framed nonempty signature vector. `Signer.signatureInput`
constructs the role-specific TLS 1.3 signed message from a transcript hash
of the negotiated suite's length. The handshake caller selects the scheme
and verifies the signature and certificate chain separately.
`CertificateMessage` preserves the Certificate request context, leaf-first
entry order, opaque DER bytes, and per-entry extensions. The decoder takes
a caller-supplied entry limit and checks the exact framing and handshake
body limit. An empty list is structurally valid; the handshake caller
checks the request context, which peer may send an empty list, and trust.
`CertificateMessage.verifyServerIdentity` requires an empty request context
and a nonempty list that starts with the server's own certificate, and
validates the server name and a chain against the caller's trust store and
time. The other entries may be in any order and may include certificates that
the chain does not need; one that does not decode is passed over. A failure is
an RFC 8446 alert: 47 for a request context, 50 for an empty list, 43 for a
needed key, signature algorithm, or critical extension that is not supported,
45 for a certificate that has expired or is not valid yet, 48 for an unknown
issuer, and 42 for every other refusal, also for a needed signature with MD5 or
SHA-1 and when the missing issuer may be the entry that does not decode. The
resulting `ServerIdentity` is not proof that the peer holds the key.
`ServerIdentity.verifySignature` requires an offered scheme and verifies
CertificateVerify against the validated leaf key and the supplied handshake
transcript hash. The handshake caller still checks which per-certificate
extensions were offered and verifies Finished before accepting application
data.
`CertificateRequest` preserves its request context and extension vector;
`decodeCertificateRequest` checks exact framing and rejects repeated
extensions, and `encode` writes the same body without the handshake header.
`std.net.tls.hello` decodes and encodes TLS 1.3 ClientHello and ServerHello
bodies without the outer handshake header. It checks the session ID length,
cipher-suite and compression vector framing, and exact extension lengths,
rejecting repeated extensions. It preserves suite values
and extension order, including unknown extensions, for the handshake state
to apply its negotiation rules.
A hello from before TLS 1.3 decodes as well, with no extensions when it ends
without them, so that the version checks can tell it apart. In a client hello
that offers TLS 1.3, and in a server hello with a version extension, compression
gives alert 47 and a legacy version up to SSL 3.0 alert 70. Every other legacy
version is ignored.
`ClientHello.offersTls13` checks the version vector without assuming which
version is listed first; a missing extension does not offer TLS 1.3.
`ServerHello.requireTls13` requires an exact TLS 1.3 selection. A missing
extension gives alert 70, or 47 when the random value ends with the mark by which
a server that supports TLS 1.3 reports a downgrade. Another version gives alert
47.
`ServerHello.isRetry` recognizes the HelloRetryRequest random, and
`retryGroup` reads a retry's two-byte selected group if its key-share
extension is present. The caller still enforces the retry sequence and
checks the selected group against the first ClientHello.
`ClientHello.keyShares` and `ServerHello.keyShare` decode the client
`key_share` vector and the non-retry server entry, respectively.
`encodeClientShares` and `KeyShare.encodeServerShare` produce the matching
extensions. The codecs preserve group codes, order and bytes, reject
repeated client groups and empty individual shares, and allow an empty
client vector. The negotiator checks the groups and their relative order
against `supported_groups` and validates the selected share.
`ServerHello.validateTcp` compares a final ServerHello in the certificate
profile with the ClientHello sent on that connection. It checks the negotiated
TLS version, legacy session ID echo, supported and offered cipher suite, and
whether the selected group was both advertised and sent as a client key share.
An extension that the client did not send gives alert 110, and a repeated one or
one of another message alert 47. The result carries the
decoded record suite and peer share. The key exchange validates the peer key
material, and a handshake that received a retry also checks consistency with
that retry.
`ServerHello.validateTcpRetry` checks the retry against the original
ClientHello. A group request must name an advertised group for which the client
sent no share. A cookie, which the client did not have to offer, must contain a
nonempty, exactly framed opaque value.
At least one request must change the next ClientHello. The returned
`RetrySelection` retains the suite, optional group, and exact cookie
extension bytes. `ServerHello.validateTcpAfterRetry` checks the cookie echo,
requires exactly the new share when a group was requested, and verifies
that the final suite and group agree with the retry. The handshake caller
tracks the sequence and admits only one retry.
`RetrySelection.rebuildClientHello` consumes the original ClientHello. It
replaces the existing key-share extension with exactly one supplied share
for the requested group and appends the exact cookie when present. A
cookie-only retry preserves the key-share extension and requires an absent
replacement. The original random, session ID, suite order and unrelated
extension bytes are preserved. The caller generates fresh key material for
a requested group.
`hello.protocols()` builds an ordered ALPN offer. `Protocols.add` accepts
opaque names of 1–255 bytes and refuses additions that exceed the extension
length without changing the existing list. `KeyShare.clientHello` builds the
certificate-based TCP offer with the supplied 32-byte random, an empty legacy
session ID, all three record suites, X25519 and P-256, one public share and
the five implemented CertificateVerify schemes. An empty server name omits
SNI; a nonempty name must be an ASCII DNS hostname and no IP literal. Its labels
may contain underscores, and one trailing dot is left out of the extension. An
empty ALPN list omits the extension. The complete extension
vector must fit its 16-bit length.
`std.net.tls.client.start(serverName, protocols, group)` generates both
the random and a fresh private share using the OS random source. `Offer.message`
returns the ClientHello with its handshake header, not a record header.
`Offer.acceptServerHello` consumes the offer and checks a non-retry
ServerHello body against it before performing key agreement. The ordered
ClientHello and ServerHello handshake messages determine the handshake traffic
keys. `ServerFlight.receive(header, payload, verifier)` processes one server
record against a `Verifier` that holds the trust store, expected host name
and Unix time. It drops only the exact compatibility change_cipher_spec
record, under any record version, and otherwise requires protected handshake
records. It reassembles
fragmented or coalesced handshake messages and enforces the order
EncryptedExtensions, an optional CertificateRequest, Certificate,
CertificateVerify and Finished. EncryptedExtensions must satisfy
`validateTcp` and fixes the ALPN result. Certificate needs a nonempty chain
without per-entry extensions, which the offer never requests, and is validated
with `verifyServerIdentity`. CertificateVerify must use an offered scheme and
verify against the leaf key. Finished must match the server handshake traffic
secret. `receive` returns `true` once Finished verifies; handshake bytes left
after Finished, an unexpected record or message, and every other failure are
terminal, and later calls return the same alert. A message that may not come
now is refused at its first byte. A protected alert record
ends the flight with that description, which `peerAlert` reports.
`ServerFlight.complete` consumes a verified flight. It returns the client's
final protected handshake record, which contains an empty Certificate when the
server sent a CertificateRequest followed by client Finished, the selected
ALPN name and a `Session` holding the application traffic keys. Before server
Finished it fails with alert 80. `Session.seal(data)` protects at most
16,384 bytes of application data as one record; larger data fails with alert
22 and leaves the session unchanged. `Session.open(header, payload)` returns
`Received.Data` with application bytes, `Received.Control` after a
post-handshake handshake record or a user_canceled alert, and `Received.Closed`
for close_notify and every later record. `peerClosed` reports whether
close_notify arrived, so a transport that ends before it was truncated.
Post-handshake messages may be fragmented or coalesced across handshake
records but must not be interleaved with another content type.
NewSessionTicket is validated and discarded: its lifetime must not exceed
seven days, its ticket must be nonempty, its extensions must be exactly
framed, and an early_data extension must carry a four-byte limit. KeyUpdate
needs a one-byte value of 0 or 1 and must end its record; it switches the
read key, and a request makes the next `seal` return a KeyUpdate record
before its data. `Session.update(request)` seals a KeyUpdate and switches the
write key. A KeyUpdate that is itself a request does not settle the answer that
this side owes. `Session.close` seals close_notify; later `seal`, `update` and
`close` calls fail with alert 80 while `open` continues. Any other
post-handshake message, including CertificateRequest, is unexpected. Any
other alert is fatal and reported by `peerAlert`. Record, message, alert and
sealing errors are terminal, and later calls return the same alert. The
socket is not handled at this layer.
The host of a `Verifier` is a DNS name or a numeric address without brackets and
port. `serverNameFor(host)` returns what `start` may tell the server about it: the
name itself, or nothing for a numeric address, which only the certificate has to
contain. The same handshake serves QUIC without records (RFC 9001).
`Offer.forQuic(parameters)` adds the transport parameters to an offer and leaves
TLS_AES_128_GCM_SHA256 as its only suite. `ServerFlight.quicHandshake` returns the
handshake traffic secrets, and `receiveQuic(bytes, verifier)` takes the octets of
CRYPTO frames in the place of records. `completeQuic` returns the last message of
the client, the application traffic secrets, the ALPN name and the transport
parameters of the server. It fails with alert 120 when the server has selected no
name. `checkQuicTicket(body)` checks a NewSessionTicket and returns `false` for an
early_data limit that QUIC does not allow.
For a HelloRetryRequest, `Offer.retry` consumes the initial offer and
returns a `RetriedOffer`. A cookie-only retry retains the private share;
a group request generates a fresh share in precisely that group. Send
`RetriedOffer.message()`, then consume the retried offer with
`acceptServerHello`. It refuses another retry and changes to the negotiated
suite. Both peers derive keys over `message_hash(ClientHello1)`,
HelloRetryRequest, ClientHello2 and the final ServerHello, including each
handshake header and excluding record headers.
`decodeExtensions` reads one length-prefixed extension vector at the
specified byte offsets (exclusive end). `encodeExtensions` returns the
vector contents without its two-byte length prefix. Both reject duplicate
extension kinds.
`decodeEncryptedExtensions` and `EncryptedExtensions.encode` read and write
the length-prefixed EncryptedExtensions body, excluding its handshake header.
`EncryptedExtensions.validateTcp` checks server responses against the original
ClientHello for the certificate-based TCP profile. It accepts an offered empty
SNI acknowledgement, a well-formed server group list when groups were offered,
and a single nonempty ALPN name that equals one of the client's offers byte
for byte. It returns the selected name or `None` when ALPN was absent. The
server group list does not affect key selection in this handshake. Other
extensions fall outside this profile.
`std.net.tls.framing` incrementally separates TLS records (five-byte header)
and handshake messages (four-byte header) across fragmented or coalesced input.
An `Inbox` returns `Pending` until a frame is available, then returns its
original header and owned body. `nextKind` returns the kind of the next frame as
soon as its first byte has arrived. The record inbox accepts two maximum-size
TLSCiphertext records. The handshake inbox is bounded to the configured
message body limit plus one header and one maximum plaintext fragment.
Overflow produces a terminal error, which is alert 22 for a record that is too
long and alert 50 for such a message. Framing does not authenticate records
or enforce the handshake sequence.
`std.net.tls.stream` runs the TLS 1.3 client handshake on a connected
`TcpStream`. `clientOptions(trust, protocols)` offers X25519 first and accepts
P-256 through HelloRetryRequest; `group` may be changed. `connect` and `accept`
switch `TCP_NODELAY` on, because the stream hands whole records to the transport.
`ClientOptions.connect(transport, host, unixSeconds, control)` consumes the
transport. The certificate must chain to `trust`, be valid at `unixSeconds`
and name `host`, which may end with a dot; a numeric host is checked but never
sent as SNI. Nothing falls back to an older version or to plain TCP. A server
that selects an older version fails with `Local(70)`, or with `Local(47)` when
its hello marks a downgrade. The resulting `Stream` owns the transport.
A `Control` carries one absolute deadline for a whole call and a copied
cancellation. Only a cancellation requested before the call is observed; the
deadline also ends a call that is waiting. It may be any time in the future, but
a send that makes no progress for 24 days fails with `TimedOut` before that.
`Stream.readAppend(output, maxBytes, control)` returns between one byte and
`maxBytes`, and zero only after close_notify. A transport that ends earlier is
`Truncated`. `Local(n)` and `Peer(n)` carry the alert that this side found or the
server sent; this side reports its own alert to the server once. Every read,
send and handshake error is final, and later calls return `Closed`.
`sendAll` returns when all bytes were handed to the transport; after an error an
unknown prefix may have arrived. `shutdown` sends close_notify and leaves reading
open. `close` never waits: it sends close_notify only when the transport accepts
it at once, then closes the transport. A read that was cancelled, reached its
deadline or found the transport ended does not prevent this close_notify.
Each direction changes its key after `rekeyAfterRecords` records, by default
1,048,576; a number below 1 or above 8,388,608 is `InvalidOptions`. At most one
KeyUpdate request is outstanding, and none follows
close_notify in either direction. A request that is due waits until the
transport accepts it at once, so a peer that does not read cannot stop this side
from reading. At most 32 consecutive records without application data are
accepted. Each hello and each encrypted flight may take 4,096 records
altogether, of which 32 may be compatibility records, also between the parts of
a message.
`isIdle` tells whether another request may use the connection. It processes
tickets and key updates that already arrived and never waits. Unread or
unrequested data, a partial record or message, the peer's close_notify and an
expired control return false. The stream must then be closed, and `close` still
sends close_notify unless an alert already reported a failure.
`hasArrived` tells whether application data or its end has arrived, so that
`readAppend` returns it without waiting. It processes the tickets and key updates
in front of it. A record or message of which only a part has arrived is no
failure here. `sendUntilInput(bytes, start, control)` sends application data from
the position `start` until the peer sends some, and returns the position up to
which it was sent. It looks for input before each record and waits at most a
tenth of a second for room before it looks again. When the transport fails while
data of the peer can still be read, it returns the position as well, and only a
later attempt to send fails. `sendFrom` is `sendAll` for the bytes from a position.
Three calls are for a program that must not wait while it sends. `sendReady(bytes,
start)` sends as far as the transport takes the bytes now and returns the position up
to which the stream has taken them. The transport can have taken a part of the last
record only. Then `hasUnsent` is true, and the next call of `sendReady` sends the rest
first, also one without new bytes. After a failure of the transport nothing can be
sent any more, but what the peer has sent can still be read. `awaitReady(interest,
control)` waits until something of the peer has arrived, until the transport takes
more, or for either of them. None of its errors ends the stream, so a program can wait
again after `TimedOut` and `Cancelled`. `isIdle` is false while `hasUnsent` is true.
`closeAfterPeer(control)` sends close_notify, stops sending and discards what the peer
still sends until the peer closes, `control` expires or 1 MiB has arrived, because
closing a socket with unread input can destroy what the peer has not read yet.
`leave()` does the same in steps that never wait. It returns true when the peer has
ended its side or the transport has failed, so that `close` loses nothing more. Before
the next step the program waits with `awaitReady`, for room as well while `hasUnsent`
is true. After the first step nothing else can be sent or read.
`refuse(alert)` closes the stream with a fatal alert of the program, such as 120 for a
protocol that it does not serve. It does not wait, so a peer that is still sending can
miss the alert.
`std.net.tls.client.Session` exposes `openedRecords`, `sealedRecords`,
`awaitingUpdate` and `midMessage` for these decisions.
`ServerOptions.accept(transport, control)` runs the server side on an accepted
`TcpStream` and returns the same `Stream` once the client Finished is verified.
The server prefers AES-128-GCM, then AES-256-GCM, then ChaCha20-Poly1305, and
X25519 to P-256. It sends one HelloRetryRequest to a client that supports one of
these groups but sent no share for it. `serverOptions(identity, protocols)`
selects the first of `protocols` that the client offers. An offer without a
common protocol fails with alert 120, and `alpn` decides whether a client
without ALPN is accepted.
A hello that does not offer TLS 1.3 fails with alert 70, whatever its legacy
fields say. A second ClientHello must repeat what the server negotiates with;
padding, pre-shared keys and extensions of other specifications may change.
The server never resumes a session. It skips up to 16,384 bytes of the early
data that a client sent with its first hello, counted without the record
protection, and refuses more with alert 10. The client is not asked for a
certificate.
`std.net.tls.server.identity(chain, key)` takes at most eight DER certificates,
leaf first, and an Ed25519 or P-256 private key. The leaf must hold the public
half of the key, otherwise the result is `KeyMismatch`. It must be an X.509 v3
certificate whose key usage and extended key usage, where present, allow TLS
server authentication, otherwise the result is `NotForServers`. The other
certificates are sent as they are, because only the client's trust store decides
about them. An extension of a chain entry, such as an OCSP response in
`status_request`, is sent only to a client whose hello has that extension.
`std.net.tls.key_share` supports the X25519 (29) and secp256r1 (23) TLS
groups. `Group.generate` uses secure randomness; `Local.publicKey` returns
the wire-format public share, and `Local.agree` consumes the private share
to produce a 32-byte shared secret. It rejects incorrectly sized X25519
shares, all-zero X25519 results, and invalid or compressed P-256 points.
Ed25519 and X25519 key operations borrow byte views as receivers. QUIC
header classification, packet opening, and TLS handshake message encoding
use their byte inputs as receivers. Batch frame encoding mutates the supplied
frame array, and version negotiation takes a readonly view of the local
version preference order.
QUIC scalar wire values likewise own packet-number restoration/truncation,
varint and typed framing encoders, reserved-version classification, transport
parameter emission, stream-identity validation, and Initial/Handshake header
construction as qualified instance methods. These migrations retain their
existing result, ownership, and wire-byte contracts without adapter functions.
An inherent method on a built-in receiver retains its declaring module in its
semantic identity. Thus separate modules may define the same member name on
`UInt64`; a qualified flow such as `value -> varint.encode` selects the method
from that module, while a bare member name selects only the current module's
extension. The compiler must reject neither pair as a global duplicate and must
not choose one through an unrelated lexical fallback.

Concrete array storage types are also valid inherent owners. `impl [UInt8]`
defines a readonly byte-view receiver without introducing a nominal wrapper;
matching fixed, growable, and bounded byte arrays borrow that view with no copy
or allocation. An exact storage owner such as `[UInt8; 32]` is considered before
the compatible `[UInt8]` view. Array method identity includes the declaring
module and canonical storage spelling, so imported qualified calls resolve the
same way as module-qualified primitive methods.

The library layering contract is `std -> sys`. `std` owns portable public APIs,
domain values, and pure algorithms; `sys` owns only irreducible target and OS
primitives. `sys` must not import `std`, and a public feature must not remain in
both namespaces after its replacement path is verified. Existing protocol code
under `std.net.quic` is migrated incrementally into `std.net.quic`; this transition
does not authorize new portable APIs to accumulate under `sys`.

The portable path type is `std.path.Path`. Its lexical operations are pure.
The host-dependent methods live in the `std.path` runtime fragments under
`stdlib/sys/runtime`. The `std.directory` module consumes the same Path and
returns the low-level `sys.directory.kind.Kind` code for each entry. The
bootstrap projection uses the same nominal identity.

`std.path.components(text, style, limits)` creates a bounded lexical
`Components` iterator over borrowed UTF-8 input. It reuses the existing
`std.path.Style` identity; it neither introduces a second owned `Path` nor
performs filesystem access. `Limits` explicitly bounds input bytes, component
count, and bytes per component. All limits are nonnegative, and zero is a real
ceiling. Construction rejects an overlong input, its first NUL byte, and
unsupported or malformed prefixes before exposing any component.

`Components.next(mut self)` returns `Result<Option<Component>, Error>`.
Each component contains only its `Kind`, original byte offset, and byte length.
The iterator retains a private source loan; component metadata does not retain
that loan. Count and size checks precede cursor mutation, so a failed call
preserves the iterator and repeated calls report the same error. Roots and
prefixes count toward both limits. `offset` points immediately after the last
returned span; end-of-input consumes remaining separators once and stays stable.

The lexical profile preserves dots, dot-dots, byte spelling, case, whitespace,
and Unicode. POSIX style splits only on slash and represents a leading slash
sequence with one root component; it does not interpret the special resolution
meaning an implementation may assign to exactly two leading slashes. Windows
style accepts slash and backslash separators. Drive prefixes preserve their
two bytes, with a separate root component when followed by a separator, so
drive-relative and rooted paths remain distinguishable. A UNC root includes
its server and share; empty or dot/dot-dot server/share, missing shares, and
three or more leading separators are malformed. Device and extended namespace
prefixes are explicitly unsupported. These namespace distinctions follow the
[Windows path naming model](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file),
but this API is not a Windows filename validator or an OS path resolver.
Ordinary colons after byte offset one remain component data. Repeated
separators and a trailing separator produce no empty or phantom component.
The precise prefix, error precedence, and byte-span contract is
`scripts/contracts/path-components.json`; this API performs no normalization,
confinement, symlink lookup, allocation, source copy, or asynchronous work.

`std.text.glob.pattern(text, limits)` creates an immutable bounded matcher that
borrows validated UTF-8 input. `Pattern.matches(input)` performs a
case-sensitive whole-text match without filesystem access or normalization.
`*` matches zero or more Unicode scalar values, `?` matches exactly one scalar,
and only `\*`, `\?`, and `\\` are escapes. Separators, leading dots, newlines,
NUL, brackets, and braces otherwise remain ordinary text; this is not a POSIX
or shell expansion API.

All glob limits are nonnegative and zero is a real ceiling. Construction checks
`InvalidLimits`, pattern bytes, then escape validity. Matching checks input bytes
before spending work and consumes one bounded step per state transition,
including its terminal decision. Work exhaustion reports the byte offsets of
the next transition it could not perform without mutating either input. The
iterative last-star algorithm uses constant auxiliary storage; it does not build
an AST, enumerate paths, or allocate hidden match state. The exact profile,
precedence, cases, and offsets are fixed by `scripts/contracts/text-glob.json`.

`std.text.regex.pattern(text, limits)` creates an immutable bounded matcher
that borrows its validated UTF-8 pattern source. The supported profile is
literal scalars, `.`, concatenation, ASCII classes and non-reversed ranges,
negated ASCII classes, `?`, `*`, `+`, an initial `^`, and a terminal `$`.
Matching is case-sensitive and uses absolute-input anchors; dot excludes LF,
while NUL and CR remain ordinary input. Groups, alternation, bounded or lazy
repetition, lookaround, backreferences, named classes, and Unicode properties
are rejected rather than silently interpreted as literals.

`Pattern.scratchCells()` reports the exact caller-owned `[UIntSize; ~]`
workspace required by `find(input, scratch!)`. `find` uses two state banks,
returns the earliest byte start and then the longest byte span for that start,
and retains neither its input nor its scratch. Pattern, atom, input-byte, and
work limits are explicit; input and scratch preflight failures preserve all
scratch bytes, while work exhaustion may alter only the required prefix and a
retry reinitializes that prefix. The implementation performs no recursion,
backtracking, hidden allocation, source copy, normalization, or locale lookup.
The exact syntax, error precedence, UTF-8 byte offsets, work accounting,
ownership, and independent leftmost-longest cases are fixed by
`scripts/contracts/text-regex.json`.

`std.io.Reader` and `std.io.Writer` are public static protocols over one
caller-buffer partial-transfer primitive. Both operations return exact `Int`
progress and preserve an associated failure type without a wrapper object,
payload allocation, error erasure, or dynamic dispatch. The memory
implementations bind that failure to `std.io.Error`; effectful implementations
retain their domain error. `Reader.readInto` borrows a mutable growable-byte
destination. `Writer.writeRange` borrows a read-only growable-byte owner
and receives an exact offset and length so a generic caller can retry a partial
write without copying or removing the written prefix. Implementations validate
the range before mutation and may not retain either caller buffer. `MemoryReader` and
`MemoryWriter` implement these protocols while preserving their existing
inherent methods. A concrete `MemoryWriter` therefore keeps its source-compatible
partial `write` returning `Int`, while `writeRange` returns the same exact
progress as `Result<Int, Error>`. `std.net.socket.TcpStream` implements both
protocols by forwarding directly to `receiveInto` and `sendRange`; its methods
retain `uses Network` and `SocketError`, and add no wrapper owner or payload copy.
`std.io.file.ByteReader` and `ByteWriter` are affine adapters that consume a
`sys.file.File` or `FileWriter`, retain an explicit `UInt64` position, and
implement the same protocols with `uses File` and `Text` failure. Their
operations call position-independent `readIntoAt` and `writeRangeAt`, advance
only by successful progress, and can be consumed to recover the exact native
owner. A read fills only the caller buffer's visible length and treats native
end-of-file as successful zero progress. A write validates its complete source
range before any platform effect. Windows uses overlapped offsets, Linux uses
`pread`/`pwrite`, and browser targets return an explicit unavailable result.

`TransferPolicy` is an immutable instance owning a maximum transfer count and a
positive reusable-buffer size. Its generic `copy` method statically dispatches
consumer-defined `Reader` and `Writer` implementations, retries partial writes
from the exact unwritten range, and reports successful zero progress as
`WriteZero`. `CopyOutcome` distinguishes an observed source end from reaching
the policy limit. The copier never consumes a probe byte beyond that limit.
This slice proves imported cross-module generic protocol specialization without
a trait object or runtime dispatch.

`MemoryReader.readExactInto` remains transactional: it validates the configured
limit and complete source range before changing its cursor or the destination.
This guarantee does not extend automatically to an effectful stream.
`ReplayBuffer` supplies the explicit bounded alternative. Its generic
`readExactFrom` validates the complete request before source access, reads only
the still-required byte count into reusable adapter-owned scratch, and publishes
to the caller destination only after the entire request is present. A failed
short read retains its prefix for the next logical read. The adapter advances a
logical published cursor and never claims that the underlying file or socket
cursor moved backward. Checkpoint-capable sources may provide a separate exact
path later. `TransferPolicy.readAll` composes that replay owner with the
policy's explicit maximum and reusable chunk size. It publishes an owned
aggregate only after observing end, retains one over-limit probe for a lossless
larger-limit retry, and rejects replay capacity that cannot hold `maxBytes + 1`
before source access. Reactor protocol implementations and async buffering
remain unpublished; no unbounded aggregate helper or implicit buffer is part
of the portable protocol. This synchronous protocol
must not hide a blocking operation behind an async-looking API; future
task-returning adapters expose real suspension separately.

`std.uuid.Codec` is an immutable RFC 9562 policy value. Its pure `v4` method
accepts exactly sixteen caller-owned entropy octets; pure `v7` accepts a
`UtcInstant` plus exactly ten entropy octets. Both validate lengths before any
index and set the RFC version/variant bits. `std.uuid.Generator` separately owns
the explicit `WallClock` and `SecureRandom` instances used by effectful `v4`
and `v7`; deterministic construction never reads ambient clock or randomness.

`std.encoding.hex` and `std.encoding.base64` are pure, instance-first byte
codecs. A `Codec` creates a bounded `Encoder` or `Decoder`; repeated `write`
calls mutate that instance and `finish` consumes it. One-shot `encode` and
`decode` remain methods on the immutable codec value. Every operation accepts
an explicit maximum output size or inherits the bound fixed when the stateful
instance was created. Validation and output-length planning complete before
reserving or committing mutable state, so an error leaves the codec state and
caller-owned output unchanged.

Hex reports an exact invalid-byte offset and rejects an unfinished half-byte at
`finish`. Base64 implements strict RFC 4648 Basic and URL-safe alphabets in
padded and raw forms. It rejects whitespace, mixed alphabets, misplaced or
missing padding, non-zero padding bits, and trailing data after a padded
quantum; MIME line folding is not silently accepted. These modules perform no
native call, hidden allocation beyond the caller's requested result buffer,
ambient I/O, or target-specific fallback.

`std.encoding.binary.ByteOrder` is an immutable explicit big- or little-endian
policy. It creates a `Reader` owning only an input cursor or a bounded `Writer`
owning only output-limit and produced-count state. The caller supplies every
input slice and mutable output buffer. UInt16/UInt32/UInt64 and canonical
unsigned base-128 varints therefore add no native-byte-order dependency or
hidden buffer copy. Failed fixed-width reads and writes are transactional;
varints use at most ten bytes, reject overflow and longer-than-minimal forms,
and report the exact failing byte offset.

`std.hash.crc32.Polynomial` selects the reflected IEEE or Castagnoli polynomial
and creates a mutable scalar `Hasher`. Its `writeByte(byte)` method advances
the same state as `write(input)` on a one-byte slice. Calls may be mixed in
any order. Reading `checksum` leaves the state unchanged. The `reset` method
restores the selected polynomial's empty state. Only immutable lookup tables
are shared across instances. The fixed-input instance path is allocation-
and copy-free at O0. GZIP uses this IEEE implementation for the optional
header checksum and payload CRC. The header and payload have independent
state. Both reset at a verified member boundary.

`std.compress.gzip` is a pure, instance-first GZIP codec. A `Limits` value
constructs a `Codec` with mandatory maximum output bytes and maximum expansion
ratio. `codec -> planCompress`, `compress`, `planCompressFixed`,
`compressFixed`, `planCompressDynamic`, `compressDynamic`, `planDecompress`,
and `decompress` check bounds before producing a result. The writer emits a
deterministic RFC 1952 header. The default compression method uses RFC 1951
stored blocks (level 0). Fixed and dynamic Huffman writers share a bounded
4,096-slot latest-match table and check the worst-case output size first.
The reader accepts stored, fixed-Huffman, and dynamic-Huffman blocks, validates
canonical code trees and LZ77 distances, supports overlapping back-reference
copies across block history, and validates LEN/NLEN, optional header fields and
header CRC when present, CRC32, ISIZE, exact stream termination, output size,
and expansion ratio. Reserved block types and malformed codes fail explicitly.
`codec -> encoder()` constructs a stored-block streaming `Encoder`. Its
`write(input, output)` method emits non-final blocks immediately into the
caller-owned output while retaining only incremental CRC32, modulo ISIZE, and
bounded output accounting. It reserves the final empty block and trailer in
its limit check before mutating output; `finish: move self` emits that block,
CRC32, and ISIZE. `codec -> dynamicEncoder()` emits dynamic Huffman blocks
and keeps the partial byte across writes. Consuming `finish` flushes the
last block and the trailer. `codec -> decoder(DecoderLimits)` creates an affine,
chunk-fed transactional decoder. `write` advances the GZIP header, DEFLATE bit
reservoir, active Huffman tables, LZ history, CRC32, ISIZE, and member state;
consumed compressed bytes are not retained or reparsed. The decoder accepts at
most `maxMembers`, keeps unverified member output private, and `finish: move
self` appends the verified aggregate only when every final block, CRC32, ISIZE,
output limit, and expansion ratio is valid. Any failure leaves caller output
unchanged. `decompressMembers` uses a complete-input bulk decoder with the
same member and checksum rules as the incremental decoder. The optional
header checksum covers every header byte before the checksum itself, including
the extra field, name and comment. It starts fresh for each member.
`InvalidHeaderChecksum` points to the first checksum byte. `TruncatedInput`
points one byte past the supplied input, even when the decoder reserves space
for a trailer. For a single member, `TrailingData` points just past its eight-byte
trailer. A raw DEFLATE stream has no trailer.

`std.compress.DecodeBudget` gives Brotli and Zstandard decoders a positive
integer `maxExpansionRatio` and a positive `UInt64` `maxWorkBytes`.
`Codec.decoderWithin(budget)` uses a fresh meter. Zstandard also accepts
`decoderWithDictionaryWithin(input, expectedId, maxDictionaryBytes, budget)`.
Work counts the dictionary once, the encoded input once and the decoded
output once. Declared output is charged before expanding a block. For a
compressed Zstandard block, the remaining work caps sequence and literal
output before the block is committed. Metadata and skippable bytes count as
encoded input. Each decoder checks the ratio of total decoded to total
encoded bytes on consuming `finish` before appending to the caller's buffer.
Dictionary bytes do not increase the denominator. The two errors are
`WorkLimitExceeded` and `ExpansionRatioExceeded`. Existing constructors
derive finite bounds from their encoded, decoded and dictionary byte limits.
The work unit is a byte. It does not measure elapsed time or allocator
overhead. The output, window, frame or meta-block and codec-specific table
bounds still apply independently.

`std.compress.zstd` is the pure Sollang RFC 8878 foundation. Its `Limits` value
independently bounds encoded bytes, decoded bytes, frame window bytes, data
frame count, and each skippable-frame payload. `Limits.codec` creates an
immutable `Codec`; `Codec.encoder(expectedInputBytes)` and `Codec.decoder`
create affine state instances, while `compress` and `decompress` are one-shot
instance conveniences over the same public lifecycle. The deterministic writer
emits an independent single-segment frame with raw blocks no larger than 128
KiB. Encoder writes publish raw blocks directly to caller-owned output without
retaining input, and consuming `finish` checks the declared content size before
emitting the final block. The incremental decoder accepts raw, RLE and
compressed blocks, bounded skippable frames and concatenated data frames.
It buffers at most one compressed block at a time. Huffman and FSE tables,
recent offsets and frame history are local to a data frame. The decoder checks
each optional content checksum and appends output only after consuming
`finish` validates the entire stream, including the last frame boundary.

`Codec.decoderWithDictionary(input, expectedId, maxDictionaryBytes)` requires
a nonempty dictionary within a positive caller limit. Zero selects the exact
input as a raw prefix. A nonzero ID selects a formatted dictionary and checks
the magic, ID, entropy descriptions, three nonzero offsets within the content
and the presence of content. Training is external and the encoder emits
independent frames. The decoder owns the seed and restores it before each
data frame, including frames without an ID. A nonzero wire ID must match the
supplied ID. No dictionary is looked up implicitly. A prefix is available
only until the frame reaches its window size. Matches may span the prefix,
previous output of this frame and their own newly produced bytes. Rejected
dictionary input or a mismatched frame cannot publish partial output.

`std.archive.zip` reads and writes bounded ZIP entries without
ambient file access. `Codec.writer(WriterLimits)` creates an affine `Writer`;
`beginStored` emits one deterministic local header, `write` streams caller-owned
payload bytes without retaining them, `finishEntry` validates the declared size
and CRC32, and consuming `finish` publishes the retained bounded central
directory and EOCD. Limits independently bound encoded bytes, entry bytes and
count, name, extra, comment, central-directory storage, and work. Every failing
call leaves its supplied output unchanged. Capacity checks use subtraction-first
arithmetic, and the 65,536th entry is rejected before mutation even when the
configured entry limit is larger. Names used as textual bytes are written with
character literals; wire signatures, lengths, and binary payload octets remain
numeric. The focused contract requires deterministic two-entry agreement with
Python `zipfile`, exact Windows and Linux O0/O2 execution, LLVM assembly and
direct-call closure, affine/privacy rejection, and exact execution of the
produced wasm artifact through the repository browser harness.

For method 8, `Writer.addDeflated` accepts a complete input and an empty work
buffer. `Writer.beginDeflated(name, extra, declaredBytes, limits)` instead
returns a separate `DeflatedEntry`. Its `write` accepts successive slices,
updates the CRC, and retains only bounded metadata and compressed bytes between
calls. A failed write leaves the entry available for retry. Consuming
`entry.finish(writer!, output!)` checks the declared byte count, rechecks the
destination's remaining capacity, and commits one local record and its central
directory metadata together. No ZIP bytes are visible before this call.
`Codec.deflateDecoder` reads both stored and deflated entries. Its limits bound
compressed bytes, expansion and work in addition to the archive limits.

`std.compress.gzip.Codec.rawDeflateEncoder` produces a raw DEFLATE stream
without a gzip wrapper. Use the same initially empty output buffer for
`write(input, output!)` and consuming `finish(output!)`. Each nonempty write
emits a nonfinal fixed Huffman block, carries pending bits into the next block,
and checks space for the final block. The stream may differ across chunk
boundaries. No input slice is retained. The codec's output limit includes the
final block. For a drainable sink, `writeChunk` and `finishChunk` append to
independent buffers and report the appended counts. `finalBytes` includes any
pending bits. Pass all chunks to the same logical destination in order.

For a source of unknown length, `Writer.beginStream` accepts a stored or
deflated `std.archive.zip.stream.Compression`, emits a local header with bit 3
set and defers the sizes and CRC32. `writeStream` and `finishStream` append
payload chunks and a signed data descriptor. Each call reports the number of
output bytes, which may be drained between calls. These methods share the
entry, directory, output and work limits. The final expansion ratio is checked
before committing the descriptor. Discard an unfinished archive if a stream
cannot be finished. `Codec.zip64Writer` opts into a ZIP64 end record and locator,
64-bit descriptors and ZIP64 size fields for streamed entries. The classic
writer retains its 65,535-entry ceiling. Both APIs use bounded Int capacities
for actual buffers and archive size.

`std.archive.zip.directory.Limits.open` takes ownership of the encoded buffer
and indexes a single-disk ZIP archive. It accepts classic and ZIP64 directory
records, independent ZIP64 member sizes and both forms of the data descriptor.
Saturated `0xFFFF` disk numbers in the classic end record are accepted only when
a ZIP64 record resolves them. Any other nonzero disk number is `InvalidHeader`.
The directory fixes the boundary of a stored payload even when the same bytes
as a descriptor signature occur inside it. The index preserves directory order
and rejects local ranges that overlap or leave gaps. The encoded archive, total
decoded size, central directory, member count, work and per-member DEFLATE
limits are explicit. The archive's work allowance covers the encoded length
plus the sum of the declared decoded lengths. `count`, `entry`, `usesZip64` and
`copyName` expose metadata. `extract(index, output!)` checks the selected
payload and its CRC32 before appending any bytes. Names remain uninterpreted
bytes and no filesystem operations occur. The original streaming decoder
continues to accept one bounded entry with sizes in its local header.

`Writer.addEncrypted(name, input, compression, strength, password, limits, output!)`
writes a stored or DEFLATE entry in the WinZip AES AE-2 format. The strength is
`std.archive.zip.aes.Strength.Aes128`, `Aes192` or `Aes256`. The password is a
nonempty byte string. Each call requires `Random` for a fresh salt. The writer
owns the method 99 header and AES extra field (0x9901). Limits include the salt,
password verifier and authentication code in the encoded size. The expansion
ratio uses the compressed size without this overhead. Failure leaves the writer
and the caller's output unchanged.

`Entry.encrypted` distinguishes encrypted entries. `Archive.extractEncrypted`
accepts AE-1 and AE-2 and checks the password verifier and the ten-byte
authentication code over the ciphertext before decoding. A mismatch returns
`AuthenticationFailed` without appending bytes. AE-1 also checks the plaintext
CRC32. AE-2 requires a zero CRC field. The index checks local and central
metadata for consistency. The authentication code does not cover entry names
or directory metadata. Plain `extract` refuses encrypted entries. The low-level
`Strength.seal` and `Strength.open` operate on the WinZip AES payload only.
The password derivation parameters are specific to that format.

Brotli follows as a separate bounded codec/encoder/decoder contract over
caller-owned buffers or portable `std.io` streams; neither format adds ambient
file APIs or unbounded allocating globals. The bulk and incremental decoders
accept the same streams. The four recent distances start once per stream and
carry over from one meta-block to the next, including across metadata and
uncompressed meta-blocks. The UTF-8 literal context joins its two table lookups
with a bitwise OR. A stream may end exactly on a byte boundary, and a metadata
block may be the last meta-block. Any byte after the last meta-block is
`TrailingData`, and unused bits in the last byte must be zero.

The Zstandard decoder requires every Huffman bitstream to be consumed exactly.
An end marker that fills the last byte on its own is valid, and the codes then
start in the byte before it. Unread or missing bits are `InvalidBlock`.

`std.log` provides explicit structured logging policy without an ambient
mutable logger, global sink, implicit formatter, or hidden destination effect.
`logger(minimumLevel)` creates an immutable `Logger`. `Logger.record` applies
the level filter and returns `None` before the caller constructs structured
fields or invokes a sink; an accepted message returns `Some(Record)` containing
only its typed level and message. The caller then constructs caller-owned
`[Field]` input and invokes a concrete implementation of `Sink.write` through
static trait dispatch. A sink owns serialization and destination effects and
returns `Result<Unit, std.log.Error>`, so failures remain typed and are never
replaced by a fallback destination. This split keeps disabled logging free of
field construction and sink calls while leaving allocation, I/O, buffering,
retry, and backpressure policy explicit in the selected sink.

`std.uri.parse(text, maxInputBytes)` parses an RFC 3986 URI-reference without
performing DNS, IDNA conversion, file access, or scheme-specific network I/O.
The result retains raw percent-encoded component spans over one `SourceText`
and distinguishes an absent query or fragment from a present empty component.
`Reference` exposes component text and classification as instance methods.
Authority hosts are either a registered-name span, a numeric IPv4 value, or a
bracketed numeric IPv6 value; an unbracketed colon is reserved for the decimal
port, whose accepted range is 0 through 65535. Numeric-looking dotted hosts
must parse as IPv4 and are not silently reclassified as registered names.
The parser retains the original authority span privately for serialization;
obtain authority values through `parse` rather than constructing them externally.

`Authority.numericEndpoint(fallbackPort)` returns an owned
`Option<std.net.Endpoint>`. IPv4 and IPv6 literals reuse their parsed address
values, and an explicit port, including zero, takes precedence over the
caller's fallback. The IPv6 endpoint has zero flow information and scope ID.
Registered names return `None` and remain available for explicit DNS resolution.
The endpoint carries no URI spans or source-text borrow.

`std.uri.percent` provides immutable component-specific `Codec` values for
unreserved, user-info, registered-name, path-segment, path, query, and fragment
rules. Planning and encode/decode are instance operations with a required
maximum output size. Percent triplets are strict hexadecimal byte encodings,
errors retain the exact input offset, encoding uses uppercase hex, and decode
does not reinterpret `+` as space.

`Reference.normalizeBytes(policy, maxOutputBytes)` returns owned UTF-8 bytes.
`NormalizationPolicy` independently selects scheme and registered-name case
folding, unreserved percent decoding, percent-hex uppercasing, and dot-segment
removal; `canonicalNormalization()` enables all five. Reserved encoded bytes
remain encoded. The output bound also bounds intermediate path storage, so
an oversized intermediate path fails even if dot removal would shorten it.
`Reference.resolveBytes(reference, policy, maxOutputBytes)` uses the receiver
as the explicit base, inherits absent components, and merges relative paths.
A reference with its own scheme does not need an absolute base; other
references require a base scheme. Both operations return typed limit errors
and perform no DNS or file effects. Form encoding, IDNA, DNS, default-port
elision, and scheme-specific behavior remain separate contracts.

`std.text.json` provides strict, bounded RFC 8259 token reading and generation. A
`Reader` owns one retained `SourceText` view and yields ordered `Token` values;
string and number tokens retain raw spans so decoding and numeric precision are
explicit caller decisions. `decodeString` validates escapes, UTF-8, Unicode
scalar values, and its output bound. Reader limits independently bound input
bytes, nesting depth, token count, and decoded string bytes. Comments, trailing
commas, invalid UTF-8, lone surrogates, `NaN`, and infinities are rejected.
Repeated object names remain ordered tokens and are never silently collapsed.

`Reader.document()` produces an owned index-addressed value tree. Every `Value`
retains `sourceStart` and exclusive `sourceEnd` byte offsets in the reader's
original source. String spans include their quotes and escaped source bytes;
array/object spans include both delimiters. Decoded names and values remain
owned UTF-8 bytes, so diagnostic offsets do not depend on decoded string length.

`Reader.int64(token)` and `uint64(token)` validate the token kind, source span,
JSON number grammar, and integer range without advancing the reader. Only the
integer lexical form is accepted: a decimal point or exponent produces
`NonIntegerNumber`, even when the mathematical value is integral. Overflow
produces `NumberOutOfRange`; unsigned conversion also rejects every negative
form, including `-0`. Signed conversion accepts the exact `Int64` minimum.
`Reader.boolean(token)` and `nullValue(token)` likewise leave the cursor and
structural state unchanged. They validate the kind, source bounds, and actual
`true`, `false`, or `null` source bytes rather than trusting a public token tag.

`Reader.nameSeparator(token)` accepts a `NameTokenKind` token only after
checking its bounds and complete quoted-string span against the original
source. It skips JSON whitespace after that span and requires a colon,
returning `ExpectedColon` if absent. This read-only check leaves the reader
cursor, token count, and container state unchanged.

`Reader.skipValue()` consumes exactly the next scalar, array, or object through
the same bounded token state machine. After an object name has been read, it
can discard that member's value while preserving the following member; within
an array it preserves the following element. Nested values are validated but
are not decoded into strings, arrays, or an intermediate value tree. Input,
depth, token, and string limits remain active, including inside skipped values.
A next token that cannot begin a value yields `WrongTokenKind`. As with token
reading, parse failure retains consumed progress and does not promise rollback.

A `Writer` instance owns its structural state and growable byte buffer.
`beginArray`, `endArray`, `beginObject`, `endObject`, `name`, `nullValue`,
`boolean`, `number`, and `string` mutate that instance. Construction fixes
maximum output bytes and nesting depth. Each operation validates its complete
input and planned byte count before changing state or output, so an error is
transactional. `number` accepts an exact already-formatted JSON number rather
than choosing floating-point precision or formatting policy. `int64` and
`uint64` produce exact base-ten integer forms through the same transactional
number-writing path, including both 64-bit range boundaries. `intoBytes: move
self` requires one complete document and transfers the existing output buffer
without copying it. Parsing and generation perform no ambient file, network,
locale, reflection, or hidden serialization work.

`FixedDecimal` represents a signed integer coefficient at a declared base-ten
scale. Precision is 1 through 18, scale is 0 through precision, and the
coefficient magnitude must be below ten raised to the declared precision.
`fixedDecimal` and `decimalPolicy` validate these bounds. Zero has no sign.

`Reader.fixedDecimal(token, policy)` validates a complete number token without
moving the cursor. `valueFixedDecimal` applies the same conversion to an owned
JSON number. A policy declares one rounding mode: `Exact`, `NearestTiesToEven`,
`TowardZero`, `TowardPositive`, or `TowardNegative`. An exact conversion that
discards nonzero digits reports `RoundingRequired`. A coefficient outside the
precision bound after rounding reports `NumberOutOfRange`.

`FixedDecimal.add` and `subtract` require identical precision and scale.
`multiply` and `rescale` take an explicit result policy and round once after
exact arithmetic. `Writer.fixedDecimal` writes the declared scale in fixed
notation, including trailing zeros. It checks the output limit before changing
writer state. Conversion and arithmetic operate on integer digits and require
no floating-point or locale services.

`Reader.float32` and `Reader.float64` accept a number token with
`FloatPolicy.FiniteTiesToEven`. They validate the entire lexeme without moving
the reader and round to the nearest IEEE 754 value, with ties going to even.
They preserve negative zero and subnormal results. A result that rounds to
infinity, or a nonzero lexeme that rounds to zero, reports `NumberOutOfRange`.

`Writer.float32` and `Writer.float64` take the same policy. They write the
shortest decimal digit sequence that round-trips to the original IEEE value,
using `0` or `-0` for zero and lowercase `e` for scientific notation. The
exponent has no plus sign or leading zeros. Nonfinite inputs report
`NumberOutOfRange`. The writer checks the encoded length and output limit
before changing its bytes or structure.

`std.text.json.schema` maps a parsed JSON object to a caller-defined nominal
type. Build an `ObjectSchema` from ordered `Field` declarations. Each field
specifies its UTF-8 name, JSON value kind, whether it is required, and any
allowed string tags. Construction rejects duplicate names or enum tags and
tags on other value kinds. The schema chooses whether to reject or skip
unknown input members.

`ObjectSchema.bind` borrows a `Document` and fills caller-owned index slots in
schema order. It matches decoded names byte for byte, accepts any input member
order, and rejects duplicate known members even when skipping unknown names.
It validates required fields, value kinds, allowed tags, and the total bytes
of selected non-enum scalar payloads against the caller's limit. The caller
uses the indices after a successful bind, supplies defaults for missing
optional fields (index `-1`), and owns any explicit payload copies. A failed
bind preserves the document. Scratch slots can be reused by the next call.

On output, a nominal adapter stages a `Document` whose members follow schema
order. `ObjectSchema.write` checks their order and membership before invoking
`Writer.documentWithin`. That method uses the same whole-document validation
as `Writer.document` and also bounds the encoded staging bytes independently
of the writer's remaining output limit. A failed write preserves the writer's
bytes and structural state.

`std.text.csv` provides a bounded UTF-8 field stream over borrowed `Text`.
`standard()` creates a `Format` with CRLF record delimiters and unconstrained
column count; call `format -> reader(text, limits)` to create a reader, then
`reader! -> next(output!)` with caller-owned growable byte storage. The result
is `Option<Field>` metadata: zero-based record and field indices, decoded byte
length, and whether the field ends its record. No row array, decoded string,
output resize, or file operation is implicit. The input backing storage must
outlive the reader and cannot be mutably aliased by the output.

The quoting model follows [RFC 4180 section 2](https://www.rfc-editor.org/rfc/rfc4180.html#section-2):
commas and line breaks inside quoted fields are data, and doubled quotes decode
to one quote. The explicit profile accepts UTF-8, treats a trailing comma as an
empty final field, treats an empty document as zero records, and does not
infer headers, trim whitespace, strip a BOM, or add a phantom record after a
terminal newline. A blank record has one empty field. This is not an
unqualified strict-RFC conformance claim. `CrLf` accepts only CRLF delimiters,
`Lf` only LF, and `Either` accepts either independently, including mixed input.
Bare CR is rejected outside quotes; CR and LF inside quotes are preserved.
Other ASCII control bytes and DEL are rejected.

`Limits` separately bounds input bytes, records, fields per record, and decoded
field bytes. Negative limits or column counts are invalid; zero limits permit
an empty document. A positive expected column count may not exceed the field
limit. `Reader.next` validates one complete field before writing its decoded
prefix or advancing its private state. Every failure preserves the cursor and
the entire output buffer; `OutputTooSmall` reports the required byte count and
allows retry with another buffer. Success preserves output length, capacity,
and the unused tail. Transactionality is per field, not per record: a later
syntax, column-count, or limit failure does not retract earlier returned
fields. Extra fixed columns fail before scanning the first extra field; too
few columns fail before publishing the final field. Errors report the relevant
source byte offset, and `Reader.offset` observes the committed cursor.

`format -> writer(writerLimits)` creates a `Writer` with private cumulative
byte and record counters. `WriterLimits` bounds total encoded output bytes,
records, fields per record, and each field's decoded UTF-8 bytes. Limits must
be nonnegative and a positive `expectedColumns` must fit the field limit.
Writers require explicit `CrLf` or `Lf`; `Either` is an input policy and is
rejected with `InvalidOptions`, not silently converted to an output style.

`writer! -> writeRecord(fields, output!)` borrows a readonly `[Text]` and emits
one complete record, including its final line ending, into caller-owned byte
storage. It returns the exact encoded prefix length. Empty fields are quoted;
nonempty fields are quoted only when they contain comma, quote, CR, or LF.
Quotes are doubled, UTF-8 and spaces are preserved, and other ASCII controls
or DEL are rejected. Zero fields is `InvalidRecord`, not a blank record.

The writer checks the complete row before modifying any output byte. Size
arithmetic is bounded by the remaining encoded-byte budget, including commas,
quotes, escaping and line endings. `OutputLimit` denotes that cumulative
budget; `OutputTooSmall` reports the exact complete-record size and permits
retry with another buffer. Every failure preserves the entire output and both
counters. Success changes only the output prefix, preserving length, capacity
and tail, then advances `bytesWritten` and `recordsWritten`. Writer error
offsets are the committed byte count; `requiredBytes` is zero except for
`OutputTooSmall`. Input fields may not borrow the mutable output. No row plan,
payload allocation, output resize, filesystem access, or asynchronous work is
implicit in this pure formatter.

`std.net.http` provides a pure, bounded HTTP/1.0 and HTTP/1.1 message-head parser.
Create a `Parser` from explicit limits, then call `parser -> parseRequest(text)`
or `parser -> parseResponse(text)`. A parsed head owns one retained
`SourceText`; start-line components and fields are spans over that source.
Fields preserve input order and duplicates, and case-insensitive lookup is an
instance operation rather than an implicit dictionary collapse.

The parser requires CRLF, rejects bare CR or LF, obsolete line folding,
whitespace before a field-name colon, invalid token bytes, and invalid field
value bytes. Limits independently bound the complete head, start line, field
count, field-name bytes, and field-value bytes. One empty line before a request
line is ignored, and a request target holds only visible ASCII. Parsing stops at
the empty line and reports `bodyStart`; it does not choose message-body framing, open a socket,
resolve a host, negotiate TLS or QUIC, follow redirects, retry, decompress, or
invent timeout and cancellation policy. Those remain explicit higher layers.

A field value or reason phrase may hold octets that are not text. `fieldValue`
and `reasonText` return `Result<Text, Error>`: a value that is not UTF-8 is an
error at its first such octet, and `fieldValueBytes` returns the octets of any
value. `fieldValueHasToken` ignores empty list elements. `allowsPersistence`
tells whether the connection may stay open after the message: a `close` option
ends it, and HTTP/1.0 needs a `keep-alive` option and no `Transfer-Encoding`.
`RequestHead.expectsContinue` tells whether the client may wait for a 100
(Continue) response before it sends the content.
`parseRequestBytesRange(bytes, start, length)` parses a range in place; the
positions in the head and in an error count from the start of `bytes`.
A client that receives `ObsoleteLineFolding` calls `head! -> http.unfoldLines(offset)`
on the buffered octets, which replaces the folding by spaces, and parses again. It
returns `false` when the folded line continues no field or `offset` is not inside
the head. A line feed without a carriage return stays, so parsing the head again
refuses it.

`std.net.http.response` provides the matching pure, bounded HTTP/1.x response-
head writer. `ResponseLimits.policy` fixes the complete head, field count,
field-name, and field-value bounds. `ResponsePolicy.response` validates the
request method, version, RFC 9110 status range, reason phrase, explicit body
length, and connection mode before creating a mutable `ResponseWriter`.
`ResponseWriter.field` preserves ordered duplicates but rejects invalid token
names, invalid values, and caller-supplied `Content-Length`,
`Transfer-Encoding`, `Connection`, or `Trailer`; framing fields have one owner.
An `Upgrade` field gets the `upgrade` option that it needs in a `Connection` field
of its own, which counts as one more field.
Consuming `finish` appends the bounded automatic framing and yields a
`ResponseHead`. Its head byte buffer transfers through consuming `intoBytes`
without copying, while the body remains in caller-owned storage. HEAD and 304
suppress body transmission while retaining representation length;
informational and 204 responses omit Content-Length, and successful CONNECT is
a tunnel. Method names are case-sensitive in every HTTP module, so `head` is an
unknown method whose response has a body. This layer does not send bytes or own a
socket, timeout, server loop, content decoder, TLS session, QUIC connection, or
protocol upgrade.

`ResponsePolicy.chunkedResponse` builds an HTTP/1.1 `ChunkedWriter` for a
response with a permitted body. It rejects HEAD, CONNECT, HTTP/1.0, 1xx,
204, 205 and 304. It shares the ordinary header validation and field limits.
Consuming `finish` returns a distinct `ChunkedHead`. Its automatic suffix
uses `Transfer-Encoding: chunked` and omits `Content-Length`. Neither
writer accepts framing fields supplied through `field`.

`std.net.http.request` provides the matching pure, bounded HTTP/1.x request-
head writer. A `RequestTarget` explicitly selects origin, absolute, authority,
or asterisk form. `RequestPolicy.request` validates the method-dependent form,
version, authority, explicit body length, connection mode, and independent
head limits before returning a mutable `RequestWriter`. Ordered application
fields are appended with `field`; Host, Content-Length, Transfer-Encoding,
Connection, and Trailer remain reserved to the framing owner. TE and Upgrade are
reserved too because each needs an option in Connection, and so is Expect in a
request without content. Exactly one Host follows the request line, before the
application fields. Consuming `finish` emits the required Content-Length and
connection field, and yields a `RequestHead` whose existing bytes transfer without
a copy. POST, PUT, and PATCH without content state a Content-Length of 0; other
methods without content send no such field. TRACE and CONNECT never have content,
so a body length for them is an `InvalidContentLength` error.

CONNECT requires authority-form with an explicit port, asterisk-form is
OPTIONS-only, and fragments, user-info, controls, whitespace, targets that are
not ASCII, and invalid schemes are rejected. The host of an authority is a
registered name or IPv4 address in the characters of RFC 3986, or an IPv6 address
without a zone in square brackets. The body remains caller-owned. This layer
performs no network, DNS, TLS, redirect, decompression, timeout, cancellation, or
protocol downgrade work.

`std.net.quic.initial_engine` integrates the v1/v2 long-header parser, Initial key
derivation, header protection, AEAD, packet-number restoration, CRYPTO frame,
and ClientHello/ServerHello framing. A client Initial is padded to at least
1200 bytes. The server derives client Initial keys from the original
destination connection ID, accepts one offset-zero CRYPTO frame followed only
by PADDING, and replies with the server Initial key direction. Fixtures 929 and
933 prove the in-memory and real UDP roundtrips on Windows and Linux; these are
foundational self-interoperability checks, not yet independent QUIC endpoint
interoperability.

`std.net.quic.protection` prepares reusable header and packet keys with
`prepareHeader` and `preparePacket`. `HeaderKey.mask(sample)` produces the
header mask. `iv -> protection.packetNonce(packetNumber)` borrows a 12-byte IV
to derive the packet nonce. `PreparedPacketKey.seal` and `PreparedPacketKey.open`
use the same operation on their stored IV.

`std.net.quic.handshake_engine` applies the negotiated TLS handshake traffic
secret to v1/v2 Handshake long-header packets. `std.net.quic.application_engine`
applies the application traffic secret to 1-RTT short-header packets, validates
the destination connection ID and reserved bits, carries STREAM and DATAGRAM
frames, and advances the receive key phase only after authentication succeeds
with the next secret, which has the label `quic ku`, or `quicv2 ku` in version 2.
A key update replaces the packet protection key and the IV and keeps the header
protection key. A connection answers an update of its peer with an own one before
it sends again. It starts none itself, so sending fails with AEAD_LIMIT_REACHED
after 2^23 packets. The packet number is taken before a packet is protected and
is not used again, also when protecting or sending fails. An all-zero X25519
result ends the handshake, and a listener ignores a ClientHello with a legacy
session ID. CONNECTION_CLOSE transport/application forms and HANDSHAKE_DONE have
their RFC wire values and strict length checks.
MAX_DATA, MAX_STREAM_DATA, MAX_STREAMS, DATA_BLOCKED, STREAM_DATA_BLOCKED, and
STREAMS_BLOCKED share the same varint codec and preserve the bidirectional or
unidirectional stream-limit bit in their nominal values.
Stream IDs are connection-local 62-bit QUIC varints. Their two low bits encode
initiator and direction, leaving a 60-bit per-family sequence; stream-count
limits and local allocation reject values beyond that family range before ID
multiplication so overflow cannot alias an earlier stream.
`frame.encodeAll` and `frame.decodeAll` preserve ordered frame sequences, and
the 1-RTT application engine seals and opens that sequence as one authenticated
packet rather than requiring one frame per packet.
These engines are pure Sollang protocol slices. Their Windows/Linux
self-roundtrips are required evidence, but do not replace an independent QUIC
endpoint interoperability test or the connection-level ACK, recovery, flow
control, coalescing, and handshake-confirmation state machine.

The pure TLS layer emits and strictly decodes TLS 1.3 ClientHello,
ServerHello, and EncryptedExtensions for AES-128-GCM-SHA256 and X25519. The
ClientHello carries SNI, ALPN, supported versions, signature algorithms, key
share, and QUIC transport parameters; the encrypted extensions carry the
selected ALPN and peer transport parameters. Certificate, CertificateVerify,
and Finished framing is likewise length-checked, CertificateVerify input uses
the RFC 9846 64-space context construction, and Finished comparison consumes
all 32 bytes. The TLS state machines do not advance authentication messages on
framing alone: exact-DER pinned-certificate mode first compares the complete
certificate, parses its RFC 5280 TBSCertificate structure, accepts only an
RFC 8410 Ed25519 SubjectPublicKeyInfo whose algorithm parameters are absent,
and requires the requested server name to match a subjectAltName dNSName
exactly under ASCII case folding.
CertificateVerify then uses only that extracted key over the transcript hash
before the message; the server creates the message from the same transcript
point, and received Finished messages must match the expected verify_data.
Authentication failure moves the state to `Failed`. Exact certificate pinning
plus exact DNS SAN matching is not general X.509 path, validity, revocation,
wildcard, IP-address, or IDNA service-identity validation; those remain separate
authentication gates for a general-purpose Internet-facing QUIC endpoint.

`std.net.quic.p2p` builds an authenticated direct-peer session on that QUIC
transport. `PeerId` is the SHA-256 digest of an Ed25519 public key. A signed,
expiring `PeerRecord` binds that identity to an IPv4 endpoint and the exact
QUIC certificate used for transport pinning. `dial` verifies the record before
network access, and `dial`/`accept` then perform a nonce-based mutual Ed25519
proof over a domain-separated transcript. Neither peer trusts the rendezvous
service that delivered the record.

After authentication, `openProtocol`/`acceptProtocol` negotiate an exact
application protocol byte string. `sendMessage` and `receiveMessage` use
length-prefixed messages on the authenticated channel, `finish` closes the
application direction, and `close` closes the QUIC connection. A session uses
one bidirectional stream of its connection: authentication, protocol
negotiation, and messages share it, and a second channel needs a second
connection. This is a limit of the P2P channel and not of
`std.net.quic.Connection`, whose `openBi` and `acceptBi` return streams with
different IDs. Protocol names are limited to 1,024 bytes and messages to
60,000 bytes.

This is direct P2P for peers whose advertised UDP endpoint is reachable, such
as a LAN peer or a public/forwarded address. A `PeerRecord` is suitable for a
future rendezvous or out-of-band exchange, but the module does not claim ICE,
STUN address discovery, relay, NAT hole punching, simultaneous connect, or
NAT keepalive support. Those require concurrent endpoint driving and explicit
rendezvous/relay contracts and must remain separate layers instead of being
simulated by a direct-connect fallback.

General algorithms live in `std.algorithm` and require an explicit import.
An `Ordering { direction: Ascending | Descending }` value owns the ordering
policy; its `sort`, `binarySearch`, `min`, `max`, and `clamp` methods accept a
`Comparison` implementation whose associated `Item` matches the element type.
`Comparison.compare` borrows both inputs and returns a negative, zero, or positive
`Int`. It must define a pure, deterministic strict weak ordering. Only the sign
is significant: descending order reverses the sign test, never the integer
itself, so an `Int.min` comparison result remains valid.

`Ordering.sort` mutably borrows a caller-owned growable array and performs
unstable heapsort with worst-case O(n log n) comparisons and O(1) additional
storage. It preserves the owner, length, capacity, and element multiset without
allocating a collection or copying the whole storage. The heap exchanges elements directly in the
array. Elements may own storage. The comparator receives readonly references.
`stableSort` and `mergeSorted` require copyable elements and use initialized
storage provided by the caller. The scratch array for `stableSort` must be
distinct from the input and at least as long. A shorter scratch array
causes `InsufficientScratch` before mutation. The sort preserves the relative
order of equivalent elements. `mergeSorted` takes two sorted slices and writes
to a separate array. Both input slices may share storage. The merge places
equivalent left items before right items and returns the length of the written
prefix. It rejects length overflow, insufficient capacity, and insufficient
visible output length in that order before the first write. Both operations
preserve array owners, lengths and capacities. Overlapping a writable array
argument with another argument is a compile-time borrow error.

`binarySearch` and `binarySearchRef` borrow a slice already sorted by the
same direction and comparator. In O(log n) comparisons they return a
`SearchResult` containing the first equal index and `found: true`, or the
insertion index and `found: false` when absent. For a noncopyable needle use
`binarySearchRef`. `lowerBound` and `upperBound` locate the first element
that does not precede the needle and the first element that follows it.
`equalRange` combines these bounds into a half-open interval. `isSorted`
checks adjacent pairs. These queries borrow the elements without copying them.

An `Algorithms` value accepts a typed block that borrows one `ref T` for
each predicate call and returns `Bool`. `partitionPoint` requires a readonly
slice with a true prefix and a false suffix. It finds the first false position
in O(log n) calls, returning the length if the predicate is always true.
`partitionInPlace` mutably borrows a growable array. It evaluates the predicate
once for each original element in index order, exchanges selected elements
into the prefix, and returns the prefix length. The partition is unstable and
uses O(n) time and O(1) additional space. The array retains its owner, length,
capacity and elements, including elements that own storage.

`min` and `max` return copyable values and preserve the first input on an
equivalent comparison. `clamp` interprets its lower and upper bounds using the
same direction and comparator, accepts equal bounds, and returns
`Error.ReversedBounds` for reversed bounds rather than swapping them. These
library operations do not allocate storage; their cost excludes work explicitly
performed by a user-supplied comparator.

General-purpose sequence operations live in `std.sequence` and require an
explicit import. `range(start, endInclusive)` returns a first-class `Range`
that stores only its two `Int` bounds. `each` consumes that value as a direct
inclusive loop, so no element array is allocated. `map<R>` is declared with
`-> stream R`: when followed by `each`, every emitted value is sent directly to
that consumer without a mapped result array. Streaming stages may be chained;
the final stage is `each` or a `Unit` block function.

```sollang
public map<R> values: Range -> stream R block item: Int -> R {
    values -> each item {
        item -> yield -> emit
    }
}
```

The growable-array counterpart is named `mapArray<T, R>` because the current
language does not overload public functions by source type. One module import
provides the complete sequence vocabulary without an ambiguous `map`:

```sollang
import std.sequence
```

The Range mapper declares `R` only in its callback result and stream element:

```sollang
public map<R> values: Range -> stream R block item: Int -> R
```

For a generic block function whose source and callback input are concrete, the
callback's final expression may infer an otherwise output-only type parameter.
This keeps `Range` lazy while allowing the projected type to be any valid
Sollang value. `filter<T>` conditionally emits its input, and `tap<T>` invokes
an effectful callback before emitting the unchanged value. `take<T>` and
`skip<T>` are ordinary library stream functions, not compiler intrinsics.
Each stage receives the preceding stage's specialized stream element type.
For example, in `filter` followed by `tap` and `skip`, all three stages emit
the same element type even though their callbacks return `Bool` and `Unit`
and the last stage has no callback.
Generic parameters may also be inferred from additional arguments, allowing
`scan<T, S>` to derive `S` directly from its initial accumulator.
Ordinary generic calls and user-block calls share recursive inference for
`Option<T>`, `Result<T, E>`, `Deque<T>`, dictionary key/value types, growable and
bounded arrays, and readonly references. A bounded-array template infers its
element recursively while retaining its declared capacity and storage shape.
A different capacity fails ordinary concrete argument compatibility; a different
storage kind fails before element inference. Readonly references preserve these
same rules for primary and additional arguments. A Deque pattern infers its element only from a Deque;
shared storage with an array does not make the two factories interchangeable.
Each argument contributes to the same inference environment;
conflicting occurrences of a parameter are rejected in argument order. A
user-block source passed to `ref T` must have an addressable owner or reference,
and code generation preserves that borrow rather than passing the value as `T`.
An explicit user-block result binding has the function's declared result type.
A user-block result must have an explicit named binding when its declared return
is a fixed, growable or bounded array, any dictionary, or another type containing
owned storage. This also applies to bounded inline containers with scalar elements.
A readonly reference result is excluded from that container classification.
The source input, callback input, callback result, and function result retain
their separate contracts, including when the result is used only in interpolation.
User-block runtime argument inference visits the source value and then the
explicit arguments in source order. The callee path, callback role names, and
callback body are excluded from those argument slots.
Braces inside parameter or result type annotations belong to those types;
they do not begin a function body or end its caller-supplied block signature.

A stream function can declare pipeline-lifetime mutable state with
`value => state name!`. The initializer runs once when that stage is created;
ordinary statements run once per incoming item. `stop` requests upstream
cancellation after the current item finishes downstream processing. Every
enclosing source loop observes the same signal, including loops nested by
`flatMap`.

```sollang
public take<T> value: T, count: Int -> stream T {
    0 => state taken!
    taken! < count -> if {
        taken! + 1 => taken!
        taken! >= count -> if { stop }
        value -> emit
    } else {
        stop
    }
}
```

`scan<T, S>` combines callback execution and pipeline-lifetime state. For every
incoming `T`, the callback receives the current `S` and the item, and its result
becomes both the next state and the emitted value:

```sollang
public scan<T, S> value: T, initial: S -> stream S block accumulated: S, item: T -> S {
    initial => state current!
    current! -> yield(value) => current!
    current! -> emit
}
```

`yield` invokes the caller-supplied block and returns its result. `emit` forwards
that result to the downstream consumer. Streaming is therefore a declared
property of any user block function, not a compiler rule attached to `map`.
For a bound call such as `current! -> yield(value) => current!`, the flow result
and its binding have the block result type `S`; the receiver has type `S` and
the additional argument retains type `T`. This also applies when `T` and `S`
are different nominal types.

```sollang
values
    -> map item { item * 10 }
    -> each mapped {
        "$mapped" -> println
    }
```

The downstream `each` owns the mapped value for one iteration. Its `break` and
`continue` control the original source loop, so mapping stops as soon as the
consumer stops. A newly created owner moves through a chain of forwarding stages.
A rejected item is released by the rejecting stage. When a consumer moves
the item into a call, the callee takes over cleanup. Normal exit, early exit
and a skipped iteration each release any owner still live in that iteration.
A producer that emits directly from its first receiver has a
single-iteration source scope. Its downstream `break` or `continue` leaves that
source scope and does not target an enclosing loop in the caller. Abandoning
that source scope releases producer-owned values while retaining caller values
that survived argument evaluation. `beforeEach` runs immediately before an outer range item enters
the downstream chain. `afterEach` first emits the item and runs its callback
only after downstream processing returns. If a producer will read the forwarded input after `emit`, that input
remains borrowed through the downstream stages. This includes a read by an
`afterEach` callback. A terminal consumer may inspect the input. A consuming
move requires an independent owner.
This expresses scoped preprocessing
and postprocessing without testing the first or last inner index:

```sollang
2..9
    -> beforeEach dan { "$(dan)단" -> println }
    -> afterEach dan { println() }
    -> flatMap(1..9) dan, multiplier {
        "$dan × $multiplier = $(dan * multiplier)"
    }
    -> each line {
        line -> println
    }
```

`Stream<T>` is the affine, first-class form of a deferred producer. It is a
three-word ABI value containing an opaque context, a typed `next` function, and
a `drop` function. The value may be bound to a name, moved through a library
function, returned, and then consumed by `each`. It never owns a materialized
element collection. A second terminal use is an ownership error.
The terminal consumer makes the producer's name unavailable. A later read is
diagnosed as an unknown binding, with the same rule for `Stream<T>` and
`EventStream<T>`. The error points to the later read and names its source
module. The self-host compiler determines that visibility from the
canonical ownership moves, reachability, and reinitialization after Typed IR
lowering and blocks output before LLVM generation. This semantic ownership
result is distinct from an unnamed affine producer reuse diagnostic.

`std.sequence.defer` converts a `Range` into `Stream<Int>` by allocating only
the small producer context that stores the current and inclusive end values.
Local block pipelines continue to use fused loop lowering and allocate no
producer object at all. The public ABI is used only when the stream must become
a runtime value across a function or library boundary.

`EventStream<T>` uses the same affine producer shape but represents a hot
source whose `next` may wait for external input. Dropping it performs structured
cancellation: signal cancellation, wake or interrupt the producer, join its
worker, restore platform state, and release its fixed storage.
Every producer's third ABI word is a lifecycle callback
`void(context, destroy)`: `destroy=false` signals cancellation and wakes blocked
readers without reclaiming their context, while `destroy=true` completes
structured destruction. Cold `Stream` producers use the same callback signature;
cancellation alone leaves their deferred context intact. The callback contract
also remains consistent for joins backed entirely by cold inputs that produce
an `EventStream`.
An event join first cancels its inputs, joins every worker that can still enter
or execute an input's `next`, and only then destroys the input contexts. Nested
joins propagate cancellation without reclaiming storage still borrowed by an
outer worker. A source's worker and reader resources remain live until these
borrows have ended; an in-callback reader counter alone cannot cover a worker
that has registered a pull but has not yet entered the callback.

A local `partition` registers one consumer for every route before dispatching
its source. Dispatch begins at the final consumer registration, regardless of
registration order. Root initializers and effects between registrations run
before dispatch. Registration depends on the source, not execution of its deferred
predicates. Inside the shared loop, predicates and callbacks follow route declaration
order, with each callback preserving its own statement order. Producer and predicate
function calls retain their resolved module identity.

Stream joins accept a product of `Stream<T>` and `EventStream<T>` inputs.
`merge` and `latest` always produce `EventStream`; `concat` and `zip` produce
`EventStream` when any input is an event stream, otherwise `Stream`. Merge
and concat require identical input element types. Zip and latest preserve
input order and labels in a product element type. Latest requires copyable
elements because each update emits the current product again.

`sys.input.mouse.source(capacity, overflow)` validates the first concrete hot
input source plan. `capacity` must be in `2..65536`; invalid dynamic values are
typed `Error` results and invalid literals are rejected during compilation.
`Source.events: move self -> EventStream<Event> uses Console` starts the subscription without
a public wrapper, consumes the plan exactly once, and owns cancellation until
the stream is dropped. It is available in ordinary functions as well as `main`,
through either a flowed receiver or a direct call. Function boundaries preserve
the same affine producer ABI and target capability checks.
The caller must declare `Console`, as required by the intrinsic declaration.
Its ring buffer never grows, and `OverflowPolicy` is one
of:

- `DropNewest`: retain queued events and discard the incoming event.
- `DropOldest`: discard the oldest queued event and retain the incoming event.
- `CoalesceMotion`: replace the newest pending motion event when possible;
  button and wheel transitions otherwise use oldest-drop behavior.

Concurrent native mouse subscriptions share one reader for standard input.
The reader dispatches each complete event to every live subscription. Each
subscription applies its own capacity and overflow policy. Cancelling one
subscription wakes its consumer and leaves the others active. The first
subscription saves the original input mode. If startup fails after the mode
changes, the runtime restores it before returning failure. Dropping the last
subscription stops and joins the reader before restoring that mode. A later
subscription starts a new reader and takes a fresh snapshot.

Windows reads `MOUSE_EVENT_RECORD` values with `ReadConsoleInputW`. Linux
enables SGR 1003/1006 reporting and parses terminal input. Browser WebAssembly
rejects this blocking pull adapter with a target capability diagnostic. DOM
events require a future host-driven callback lowering because synchronous Wasm
execution on the browser main thread cannot wait for an event without blocking
its delivery.

The compiler composes these callbacks as synchronous continuations and lowers
the whole chain into the source loops. No intermediate array, iterator object,
virtual dispatch, or callback allocation is introduced. Interpolated Text is
kept as an ordered formatting plan whose holes are evaluated exactly once when
the value is produced. A following print consumer writes those evaluated
segments into the platform's buffered output sink without first allocating an
owned Text buffer. This is a general stream-value rule rather than a special
case for `flatMap` or `println`.

Importing a module exposes each direct public symbol both through the module
alias and as an unqualified name.
Async, stream, and native declarations retain their declared visibility; those
declaration forms do not export a private symbol, including symbols in another
source fragment of the imported logical module. Therefore `import std.sequence` permits both
`sequence.flatMap` and `flatMap`. An import path may also end at one public
symbol when a source wants to import only that name or assign an explicit
alias:

```sollang
import std.sequence

2..9
    -> beforeEach outer { "$outer단" -> println }
    -> afterEach outer { println() }
    -> flatMap(1..9) outer, inner {
        "$outer × $inner"
    }
    -> each line {
        line -> println
    }
```

Local declarations and explicit import aliases take precedence over names
opened by a module import. If multiple imported modules expose the same short
name, using that short name is a compile-time ambiguity. The diagnostic lists
the candidates and directs the caller to a qualified spelling such as
`sequence.flatMap` or to an alias for the module. Qualified module access
remains valid regardless of short-name collisions.

User-block callback inputs borrow the values supplied by the producer's
`yield`; naming an input does not create another owner. A callback may read
owned storage through that role, but cannot pass the role to a `move` input.
The producer retains ownership and cleanup responsibility. This rule applies
to every callback input and while inferring generic callback result types.
A callback result cannot transfer storage from a borrowed role. This
includes the role itself, an owned field, and an aggregate containing either.
The callback may return a copyable field or a separately constructed owner.

Self-host lowering preserves callback input names in declaration order for
single-stage calls and longer pipelines alike. Each input resolves its own
declared type and corresponding yielded value; a later role type cannot become
the callback result type. In the compact AST, a signature type retains its
introducing colon or arrow in `operatorKind`, so symbol collection distinguishes
role inputs from the optional callback result without assuming an input count.

Block functions may declare multiple callback inputs after `block`, separated
by commas. Calls provide the same number of item names. Inside the block
function implementation, the flowed value supplies the first callback input
and `yield` arguments supply the rest:

```sollang
pair source: Source -> Unit block outer: Int, inner: Text {
    source.outer -> yield(source.inner)
}
```

Source code can use either spelling:

```sollang
"Hello" -> print
"Hello" -> sys.io.print
"n = ? " -> readInt => n
"n = ? " -> sys.io.readInt => n
```

These functions are resolved through the same function table as user functions.
They are not parsed as keywords or statement-specific built-ins. Their only
current privilege is the global alias layer. The backend inlines the Sollang
`sys.io` wrappers and lowers the `sys.runtime` intrinsic boundary to the
selected platform I/O implementation.

The global aliases `limitParallelWorkers`, `parallelWorkers`, and
`parallelPeakWorkers` resolve to the actual declarations with those names in
`sys.runtime`. Bare and qualified calls retain the same declaration identity,
visibility, source authority, and return type. An absent or inaccessible
declaration cannot be replaced by an implicit runtime operation. A non-intrinsic
function with the same name remains an ordinary function.

On targets supporting the compute pool, `limitParallelWorkers` bounds the
requested worker count to 1 through 64 and starts the pool. Once the pool has
started, another limit request returns the existing worker count.
`parallelWorkers` starts the pool if necessary and returns its worker count.
`parallelPeakWorkers` reads the recorded peak without starting the pool.

`std.crypto.sha256.create()` constructs a `Hasher` with bounded 64-byte block
storage. Its inherent `update(mut self, source: [UInt8])` processes a borrowed
byte slice without retaining it; consuming `finish(move self)` returns the
complete `[UInt8; 32]` digest. Empty input requires no update. One-shot and
incremental hashing use this same instance contract; there is no public
`sha256.digest` convenience wrapper. The portable compression function works on
whole words and uses no table.

`std.crypto.hmac_sha256.create(key: [UInt8])` constructs an owned `Hasher`.
The key is borrowed only during construction. Its inherent
`update(mut self, source: [UInt8])` borrows each message segment without
retaining it; `finish(move self)` consumes the instance and returns the
complete `[UInt8; 32]` MAC. Empty updates do not change the result, and
segment boundaries do not change the MAC. One-shot input uses the same
instance contract; there is no public `hmac_sha256.digest` wrapper.

`std.crypto.sha512` exposes `digest384(self: [UInt8]) -> [UInt8; 48]` beside
`digest`; both share one compression loop and differ only in the FIPS 180-4
initial state and the truncated output. `std.crypto.hmac_sha384.create(key)`
constructs the owned SHA-384 `Hasher` with a 128-byte block; keys longer than
128 bytes are first hashed. `update` borrows each message segment and `finish`
consumes the instance and returns all 48 MAC bytes. There is no one-shot
`hmac_sha384` wrapper. `std.crypto.hkdf_sha384` defines `extract`,
`expand12`, `expand32`, and `expand48` on borrowed `[UInt8]` views with the
RFC 5869 semantics used by `TLS_AES_256_GCM_SHA384`.

`std.crypto.chacha20_poly1305.prepare(key: [UInt8; 32])` returns an immutable
`Key` holding the eight ChaCha20 key words. `seal(self, nonce: [UInt8; 12],
aad: [UInt8], plaintext: [UInt8]) -> Sealed` follows RFC 8439: block counter
0 derives the Poly1305 one-time key, encryption starts at counter 1, and the
tag covers the zero-padded AAD, ciphertext and both little-endian lengths.
`open(self, nonce, aad, ciphertext, tag: [UInt8; 16]) -> Open` compares the
complete tag without an early exit and returns `InvalidTag` before producing
any plaintext.

`std.crypto.aes128.prepare192(key: [UInt8; 24])` and
`std.crypto.aes128.prepare256(key: [UInt8; 32])` expand the 208-byte AES-192
and 240-byte AES-256 schedules into the same `aes128.Key`. `encryptBlock`
uses 10, 12 or 14 rounds according to the schedule length. `std.crypto.aes128_gcm.prepare256` builds the
matching GCM `Key` for `TLS_AES_256_GCM_SHA384`; `seal` and `open` are shared
with AES-128-GCM. For both key sizes, `open` compares all 16 tag bytes
without an early exit. Any difference returns `InvalidTag` before decryption.
CPU-specialized `encryptBlock` kernels accelerate only the
176-byte AES-128 schedule and run the portable rounds for every other length.

`std.crypto.p256` implements NIST P-256 (secp256r1) for TLS 1.3 key exchange
and for the ECDSA signatures of TLS 1.3 and X.509. `decodePublicKey(bytes:
[UInt8]) -> Result<PublicKey, Error>` accepts only the 65-byte SEC 1 form
`0x04 || X || Y`, rejects coordinates not below p and points off
`y^2 = x^3 - 3x + b`, and returns `InvalidLength` or `InvalidPoint`.
`preparePrivateKey(bytes: [UInt8])` takes a 32-byte big-endian scalar in
`[1, n - 1]`; `generatePrivateKey() uses Random` draws secure bytes and
rejects scalars outside that range. `PrivateKey.publicKey` returns `d * G`,
and `PrivateKey.sharedSecret(peer)` returns the 32-byte big-endian affine X
coordinate of `d * Q` as the raw ECDH secret. `PublicKey.encode` writes the
65-byte uncompressed form. `PublicKey.verify(digest: [UInt8], signature:
[UInt8]) -> Bool` checks a 64-byte `r || s` ECDSA signature; digests longer
than 32 bytes use their leftmost 256 bits. `PrivateKey.sign(digest: [UInt8]) ->
Option<[UInt8; 64]>` returns such a signature with the deterministic nonce of
RFC 6979 and HMAC-SHA-256. It verifies the signature before it returns it, and a
failed check gives `None`. `signature -> p256.encodeSignature` writes such a
signature in the DER form that X.509 and TLS use. Point addition and doubling use
complete formulas, so no input takes a special path.

`std.crypto.ed25519` implements RFC 8032 Ed25519 as methods of borrowed byte
views. `publicKey(self) -> Result<[UInt8; 32], Error>` derives the public key of
a 32-byte seed, and `sign(self, message: [UInt8]) -> Result<[UInt8; 64], Error>`
signs a message with a seed. `verify(self, message: [UInt8], signature: [UInt8])
-> Result<Bool, Error>` checks a signature with a 32-byte public key. A seed, key
or signature of another length returns `InvalidLength`. `verify` also returns
`InvalidScalar` when the second half of the signature is not below the group
order, `NonCanonical` when the y coordinate of a point is not below the field
prime, and `InvalidPoint` when a point is not on the curve or has small order.
`generateSeed() uses Random` draws a seed from the secure source.

`std.crypto.x25519` implements the RFC 7748 function as methods of borrowed byte
views. `scalarMultiply(self, coordinate: [UInt8]) -> [UInt8; 32]` multiplies a
peer coordinate by a private scalar, `publicKey(self) -> [UInt8; 32]` multiplies
the base point, and `generatePrivateKey() uses Random` draws a scalar. Both views
must hold 32 bytes, so a caller checks the length of a received coordinate first.
The result is all zero for a peer coordinate of small order. A key exchange has
to reject that value; `std.net.tls.key_share` does so.

The modules above treat keys, seeds, private scalars, signature nonces and hashed
input as secret. In the x86-64 code of both compilers, with and without
optimization, a secret decides no branch, no memory address and no operand of a
division instruction. This holds for SHA-256, SHA-384, SHA-512, HMAC, HKDF, the
TLS 1.3 key schedule, ChaCha20-Poly1305, GHASH, X25519, Ed25519 key derivation
and signing, and P-256 key derivation, key agreement and signing, with the
CPU-specialized kernels and with the portable code. A failed `open` does not
reveal where the tag differs. Lengths and public inputs may decide branches and
addresses. `scripts/probes/crypto-constant-time` checks the generated code of
these operations with several secrets.

The guarantee does not cover the following. The portable AES rounds and the AES
key schedule read the substitution table at addresses that depend on the key and
the data, and the rounds branch on the data. The processor's AES instructions
replace only the rounds of AES-128. P-256 key generation and signing draw
another number when a private scalar or nonce candidate is zero or not below the
group order, about once in 2^32 cases, and this shows only that the discarded
candidate was out of range. Signature verification takes only public values and
may branch on them. AArch64 and WebAssembly code is not checked. The language
has no type for secrets, so a caller that compares, branches on or indexes with
a secret loses the guarantee for that value.

`std.crypto.rsa` implements RFC 8017 RSA signature verification for TLS 1.3
and X.509. `preparePublicKey(modulus: [UInt8], exponent: [UInt8]) ->
Result<PublicKey, Error>` takes the big-endian `RSAPublicKey` integers,
ignores leading zero bytes, and requires an odd modulus of 256 to 512 bytes
(`InvalidModulus`) and an odd exponent from 3 to 2^64 - 1 (`InvalidExponent`).
`PublicKey.verifyPkcs1(hash: Hash, digest: [UInt8], signature: [UInt8]) ->
Bool` checks RSASSA-PKCS1-v1_5 with the DER `DigestInfo` for `Hash.Sha256`,
`Hash.Sha384`, or `Hash.Sha512`; `PublicKey.verifyPss` checks RSASSA-PSS with
MGF1 over the same hash and a salt as long as the digest, as TLS 1.3 requires.
Both take a precomputed digest of the hash length and return `false` for a
wrong digest length, a signature not exactly the modulus length or not below
the modulus, and any encoding mismatch. Exponentiation uses 16-bit Montgomery
limbs over public data only; the module provides no signing or decryption.

`std.crypto.x509` decodes RFC 5280 certificates and validates a TLS server
path. `decode(der: [UInt8]) -> Result<Certificate, Error>` requires strict
definite-length DER with no trailing bytes, a v1 or v3 `TBSCertificate`
whose signature algorithm equals the outer one, and UTCTime or GeneralizedTime
validity, which is converted to Unix seconds in a `Long`. Supported keys are
RSA with a modulus of 256 to 512 bytes, uncompressed P-256 points, and Ed25519;
a key of these kinds that is not valid is `InvalidKey`. Supported signatures
are RSASSA-PKCS1-v1_5 or RSASSA-PSS (RFC 4055 parameters with a salt as long as
the digest) over SHA-256/384/512, ECDSA over P-256 with SHA-256 or SHA-384,
and Ed25519. Extensions read are basicConstraints, keyUsage,
extendedKeyUsage, subjectAltName, and nameConstraints; a repeated extension is
`Malformed`. A certificate with another key, signature algorithm, or critical
extension still decodes. An unsupported key verifies nothing, an unsupported
signature is never valid, and a certificate with an unknown critical extension
or with more than 64 extensions can only be an anchor.

`Certificate.signs(child)`, `isValidAt(unixSeconds)`, `matchesHost(host)`, and
`allowsServer()`, which reads the version, keyUsage, and extendedKeyUsage,
expose the individual checks. `Certificate.verifyTls(scheme, message,
signature)` checks the exact TLS 1.3 CertificateVerify input with the
certificate's public key for RSA-PSS-RSAE with SHA-256/384/512, DER-encoded
ECDSA with P-256/SHA-256, or Ed25519. It does not construct the TLS signature
input or validate trust, usage, validity, or host identity.

Host matching uses only subjectAltName; the subject common name is never used.
An IPv4 or IPv6 address, the latter without brackets and in any RFC 4291 text
form, matches only an iPAddress entry with the same 4 or 16 bytes. Any other
host matches a dNSName under ASCII case folding, with or without one trailing
dot of the host; underscores are ordinary characters. A leftmost `*` label
stands for exactly one label and needs at least two labels after it. Text that
is neither an address nor a DNS name matches nothing.

`trustStore()` creates a `TrustStore`; `add(certificate)` moves in an anchor,
and `verify(leaf, intermediates, host, unixSeconds) -> Result<Unit, Error>`
requires the leaf to be valid at the given time, to permit serverAuth and
digitalSignature when those extensions are present, and to match `host`, then
searches the unordered intermediates for a path to an anchor. Each intermediate
must sign its child, be a CA with keyCertSign, permit serverAuth when it has
extendedKeyUsage, satisfy its pathLenConstraint, which does not count
self-issued certificates, and be valid at that time. An anchor is trusted by
name and key: its own signature and its other extensions do not matter, and
only its validity and its name constraints are checked. A leaf that is itself
an anchor needs no issuer.

Names chain by equal bytes. When several certificates have the name of an
issuer, each is tried, so cross-signed and renewed certificates work in any
order, and a certificate that the path does not need has no influence. One
search chooses at most eight intermediates, verifies at most 32 signatures, and
makes at most 262,144 comparisons of a name with a name constraint, where long
ones count as several. `ChainTooLong` reports that a search without a result met
one of these limits.

Name constraints apply to the host, the subject, and all alternative names of
the certificates below, except self-issued intermediates. DNS names, IP
addresses, mail addresses, URIs, and directory names are compared. A constraint
for mail addresses is a mailbox, a host, or a domain that starts with a dot, and
one for URIs is a host or such a domain; the `emailAddress` of a subject counts
as a mail address when the certificate has no alternative names. UTF8String,
PrintableString, IA5String, and VisibleString values in directory names compare
without regard to their string type, ASCII case, extra spaces, and ASCII control
characters, of which TAB, LF, VT, FF, and CR count as spaces. The attributes of
a relative name match in any order.

What cannot be compared counts as not permitted and as excluded: a constraint
that is not a name of its form, such as `*.test` for DNS names, a mail address
or a URI without a DNS name as its host, a value of another string type that
differs, and a relative name with more than eight attributes. A constraint for
another form of name, with a distance, or with an address range that is not 8 or
32 bytes long is `UnsupportedExtension` where a name of that form appears.

Other errors report the failed check that came closest to a complete path:
`InvalidSignature`, also for a signature that relies on MD5 or SHA-1,
`UnsupportedAlgorithm`, `UnsupportedExtension`, `NotAuthority`, also for a name
that the constraints do not allow, `PathLength`, `KeyUsage`, `NotYetValid`, or
`Expired`, otherwise `UnknownIssuer`. Revocation and certificate policies are
not implemented.
The current purpose-oriented file and random libraries follow the same wrapper
pattern:

```sollang
seedRandom value: Int -> Unit
randomBelow maxExclusive: Int -> Int
std.crypto.random.bytes count: UIntSize
    -> Result<[UInt8; ~], std.crypto.random.Error> uses Random

openIntWriter path: Text -> Unit
writeInt value: Int -> Unit
closeIntWriter: -> Unit

openIntReader path: Text -> Unit
closestInt target: Int -> Int
closeIntReader: -> Unit
```

`seedRandom` and `randomBelow` are deterministic workflow primitives and are
not cryptographic. `std.crypto.random.bytes` allocates an independently owned
byte array and fills it from the operating-system cryptographic source:
`BCryptGenRandom` with `BCRYPT_USE_SYSTEM_PREFERRED_RNG` on Windows and
`getrandom` on Linux. Failure is returned as `Error.Unavailable`; it never
falls back to the deterministic generator. The declaration, runtime helper,
and Windows `bcrypt.dll` import are emitted when the intrinsic symbol has a
lowered function or call result type in the emitted source set. This matches
the current whole-package function emission model: a runtime definition must
not be restricted to the entry-point reachability closure while non-root
function bodies are still emitted. `wasm32-browser` rejects the capability
until a host cryptographic random source is explicitly provided.

The legacy sorted-`Int` file format is binary, little-endian, signed 64-bit records.
`writeInt` appends to the current writer through an internal buffer. `closestInt`
expects the current reader file to be sorted ascending and performs a binary
search over fixed-width records. General affine sync/async file handles,
position-based reads/writes, canonical scalar I/O, mapping, and explicit
user-value serialization are specified in the later file sections. Broader
text/binary codecs remain format-specific library work.

The 100,000,000-record generator avoids a separate sort by dividing
`1..1,000,000,000` into 100,000,000 10-wide buckets and choosing one
pseudo-random value from each bucket in increasing bucket order:

```sollang
main {
    "artifacts/random-sorted-100m.i64" -> openIntWriter
    20260708 -> seedRandom

    1..100000000 -> each bucket {
        bucket - 1 => zeroBased
        zeroBased * 10 => base
        10 -> randomBelow => offset
        base + offset + 1 => value
        value -> writeInt
    }

    closeIntWriter
}
```

This produces sorted unique values with one pseudo-random choice per bucket. It
is not a uniform sample over all possible 100,000,000-element subsets of
`1..1,000,000,000`.

## HTTP Message Body Framing

`std.net.http.body` is the pure RFC 9112 message-body boundary over an already
parsed head. Construct `BodyPolicy` from explicit encoded, decoded, chunk-line,
trailer-byte, and trailer-field limits. Use `policy -> request(head)` or
`policy -> responseContext(method) -> plan(head)`, then create an affine
`BodyDecoder`. Feed a complete caller-owned view through
`decoder! -> write(input, output!)`. When a receive buffer also contains a
header prefix or pipelined suffix, use
`decoder! -> writeRange(input, offset, length, output!)`; it validates the
range before decoder/output mutation and reports `BodyProgress.consumed`
relative to that range without copying input. Advance the caller's cursor by
`offset + consumed` and retain the remaining bytes because consumption stops
before the next pipelined message. Consuming
`finish` completes close-delimited response bodies and rejects incomplete
fixed-length or chunked bodies. Preserve RFC precedence: reject simultaneous
Transfer-Encoding and Content-Length, reject duplicate Content-Length under
the strict security policy, give HEAD/1xx/204/304 no body, and expose successful
CONNECT as a tunnel. The decoder validates chunk CRLF and trailers incrementally
without retaining the complete encoded input. It still performs no socket I/O,
content decoding, client pooling, server orchestration, timeout, redirect, retry,
or cancellation.

`chunked` is the only transfer coding that the decoder removes. The
Transfer-Encoding fields of a request or response together must name it exactly
once and without a parameter; empty list elements are ignored. Any other coding,
or none, is an `InvalidTransferEncoding` error, so content never reaches the
caller still encoded. Chunk extensions follow the RFC 9112 grammar, with optional
whitespace around `;` and `=`, and have no effect. A trailer line that begins with
whitespace continues the field before it. After a decoding error, every later
`write` and `completion` returns the same error. A range that is not inside the
input is refused without an effect on the decoder.

`BodyDecoder.completion()` performs the same terminal-framing check without
consuming the decoder. Use it only when an affine aggregate such as
`RequestBody` must validate one projected field and then move the complete
aggregate exactly once; ordinary standalone decoder callers should keep using
consuming `finish()`.

## HTTP/1.x Server Requests

`Connection.readRequest` returns only requests with a well-formed head, a valid Host
and content whose end is certain. For any other request it sends an answer without
content, closes the connection and returns the reason as `Error.Http`. The answer is
414 for a target above the head or start line limit, 431 for fields above a limit,
413 for a length above 2_147_483_647, and 400 for everything else: a malformed head,
content without a certain end, or a Host that `RequestHead.validateHost` refuses. An
HTTP/1.1 request needs one Host field and an HTTP/1.0 request has at most one. Its
host and port can be empty; user information, an IPv6 zone, a future IP version and a
port above 65535 are refused. The target can be any visible ASCII: whether its form
fits the method is for the handler to decide.

`RequestBody.readInto` answers content that is malformed or exceeds a limit of the
policy in the same way: with 413, with 431 for trailers, or with 400. That includes a
declared length above the policy, which is an error of the first `readInto`. The
connection can then only close, and `finish` returns the same error. A handler that
wants to answer itself can ask `policy -> request(request.head)` before `openBody`.
There is no answer after a transport error, for a client that leaves, or when earlier
responses still fill the send buffer. These answers have no Date field, because the
functions have no `Clock` effect; an application with a clock adds the field to its
own responses.

When the client may wait for a 100 (Continue) response and none of the content has
arrived, `readInto` sends that response before it waits for the content. A handler
that answers without `openBody` sends the final response instead.

## HTTP/1.x Server Response Streaming

`Request.beginResponse(head)` checks request framing and buffered suffixes
before it sends the head. It returns an affine `ResponseStream`. A response
with a suppressed payload starts with zero bytes remaining. For other
responses the head fixes the exact byte count. Tunnel responses are rejected.
`write(bytes)` borrows the buffer, consumes the sender and returns its successor
only when the full chunk was sent. A chunk larger than `remaining()` fails
before that chunk reaches the peer. `finish()` rejects a short body and
returns a reusable connection only after a complete persistent message.
`abort()` closes without sending any more bytes. The single-buffer
`Request.respond` checks the payload length before it commits the head.

The head must answer the actual request, whatever method it was built for. A 1xx
head is an `InvalidStatus` error, because a final response would still be missing.
A body for a HEAD request is `ResponseBodyNotAllowed`, and a 2xx head for CONNECT
is `TunnelUnavailable`. A head that was built for HEAD and states a length is a
`BodyLengthMismatch` for any other method, unless its status is 304. In each case
nothing is sent and the connection closes.

The request can end a connection that the response head would keep. When
`request.head -> allowsPersistence` is not `Ok(true)`, the whole response is sent,
the connection closes, and the outcome is `Closed`. A program that asks first can
build the head with `ConnectionMode.Close` and so announce the close.

After a complete response the connection closes in stages (RFC 9112 section 9.6),
because a reset could take the end of the response with it. The server ends its own
side, discards what still arrives, and waits for the client to close:

- up to about one second after a refusal, when content of the request is missing, or
  when more input arrives during the wait;
- up to about a tenth of a second when the client has sent more than the request, or
  when the request allows another one, which can already be on its way;
- not at all when the client has announced the end.

The server counts these times in waits of ten milliseconds. A coarse system timer
makes each wait longer, so a second becomes about 1.6 seconds on Windows, and more on
a busy computer.

After 1 MiB of further input, or less in many small parts, the server closes at once.
`abort`, `Connection.close` and every error of a response close at once too.

`Server.close()` closes the listener. `Server.shutdown(deadline)` also stops
accepting connections and returns a `Drain` with one monotonic cutoff.
Shutdown is cooperative. Accepted connections are separately owned. Pass
each outstanding sender and its exact unsent suffix to `Drain.finish`.
This consumes the sender, checks the clock and updates the socket timeout
before bounded writes. It closes the connection even when the original
head allowed reuse. A wrong clock, timeout, length mismatch or socket error
is a `DrainError`. The client gets waits for about a tenth of the time that is left
to close, so the other responses keep theirs. The API cannot revoke independent
owners held elsewhere.
It does not schedule concurrent responses.

`Request.beginChunked(head, maxBodyBytes, maxChunks)` checks the actual
method, version and persistence requirements before sending any bytes. A
`ChunkedStream` consumes one chunk and its byte count per nonempty `write`.
Each call sends a hexadecimal size line, the caller's payload and a CRLF.
An empty write consumes no capacity and sends nothing. Consuming `finish`
sends one terminal zero chunk with an empty trailer section and follows the
same connection rules as a completed fixed-length response. `abort`, limit
failures and transport errors close without a terminator. `Drain.finishChunked`
may send one last bounded chunk, then the terminator. Every write shares the
shutdown deadline, and the drain always closes the connection. Extensions and
response trailers are outside this interface.

## HTTPS Client

`std.net.http.secure` sends HTTP/1.1 requests over TLS 1.3.
`PoolOptions.open()` fixes the trust store, version policy, key-share group,
parser and body limits of a `Pool`. A Pool keeps only connections that it opened
itself, so a connection that was verified under another policy never carries its
requests. The Pool offers exactly `http/1.1` in ALPN.
`RequireHttp11` refuses a server that completes TLS without selecting a
protocol, and `AllowAbsentAlpn` accepts it as HTTP/1.1. A server that offers only
HTTP/2 fails the handshake. `std.net.http.http2.client` and `std.net.http.http3.client`
are the clients for HTTP/2 and HTTP/3. This Pool does not speak them, and no failure
falls back to another version or to plain HTTP.
`Pool.send(endpoint, host, unixSeconds, head, content, control)` takes a numeric
endpoint; DNS, redirects and content decoding remain steps of the caller. `host`
must equal the host of the request's authority, otherwise `HostMismatch` is
returned before any network access. When a connection is opened, the certificate
is verified for that host at `unixSeconds`, and no request byte is sent before
verification succeeds. A connection that is already open was verified when it was
opened. It is used without checking its certificates again, also when they have
expired since.
An idle connection is reused only for the same endpoint and the same authority,
and only while `Stream.isIdle` holds. Data that arrives before the first request
of a new connection is `UnexpectedResponseBytes`, and an end is `PeerClosed`; no
byte of the request is sent then. A failed request is never repeated, including
one that failed on a reused connection.
While the client sends content, it looks for an answer (RFC 9112 section 9.5). A
final response with a status of 300 or above that closes the connection means that
the server does not want the content. The client then does not send the rest,
`receive` returns this response, and the connection closes after it. After any
other final response head the client sends the rest without looking again. It
reads the rest of a response only when it has sent all content. A server that does
not read on until then makes the call end with `TimedOut`. A server that refuses
content should go on to read for a while, because the reset that follows an
immediate close can take the answer with it.
`Exchange.receive`, `Response.openBody` and `ResponseBody.readInto` follow the
plain client, also for interim responses and line folding, with one deadline for
each call. A `control` that was cancelled or has expired before `readInto`
delivers nothing, not even bytes that already arrived, and leaves the body as it
was. Any other error of an exchange ends its connection. The client closes it with
close_notify, unless the TLS stream has failed itself, and the call returns the
original error. A body that ends with the connection is complete only after
close_notify; a cut connection is an error.
`ResponseBody.finish` requires the complete body and returns `Reusable` when both
sides allow persistence. `Pool.retain` stores that connection, closing the
oldest idle one above `maxIdle`. It closes a connection that another Pool opened
and returns `false`.

## HTTPS Server

`std.net.http.secure_server` serves HTTP/1.1 over TLS 1.3 with the request and
response states of `std.net.http.server`. `ServerOptions.listen()` fixes the
listener, the request limits, the TLS identity and the ALPN policy. The server
offers exactly `http/1.1`, so a client that offers only other protocols is
refused during the handshake. The section HTTP/1.1 and HTTP/2 on One Port has a
server for both.
`Server.accept(control)` waits for one TCP connection and returns a `Pending`.
`Server.handshake(pending, control)` runs the TLS handshake, so a slow client does
not keep the listener busy, and a failed handshake closes only that connection.
Every call that can wait takes one `std.net.http.client.IoControl` for all its
work. A `control` that was cancelled or has expired before the call is an error
even when the bytes have already arrived.

`ConnectionOptions.accept(channel)` consumes a TLS stream that the program has
accepted itself and returns a `Connection` without waiting. It has the request
limits and the ALPN policy of `ServerOptions`. A stream that has selected another
protocol than `http/1.1`, or none although the policy requires one, gives
`Local(120)` and the client the alert 120. Every error closes the stream.
`Server.handshake` ends in the same call.
`ServerOptions.listenWith(protocols)` offers other protocols before `http/1.1`, and
`Server.negotiate(pending, control)` runs only the TLS handshake, so that the program
can give the stream to the module of the protocol.

`Connection.readRequest` returns only requests with a well-formed head, a valid Host
and content whose end is certain. For any other request it sends an answer without
content, ends the connection within the time that `control` has left, and returns
the reason as `Error.Http`. The answer is 414 for a target above the head or start
line limit, 431 for fields above a limit, 413 for a length above 2_147_483_647, and
400 for everything else. An HTTP/1.1 request needs one Host field and an HTTP/1.0
request has at most one. Its host and port can be empty; user information, an IPv6
zone, a future IP version and a port above 65535 are refused.

`RequestBody.readInto` answers content that is malformed or exceeds a limit of the
policy in the same way: with 413, with 431 for trailers, or with 400. That includes a
declared length above the policy, which is an error of the first `readInto`. The
connection can then only close, and `finish` returns the same error. A handler that
wants to answer itself can ask `policy -> request(request.head)` before `openBody`.
The answers of the library have no Date field.

When the client may wait for a 100 (Continue) response and none of the content has
arrived, `readInto` sends that response before it waits for the content. A handler
that answers without `openBody` sends the final response instead.

The response head must answer the actual request, whatever method it was built
for. A 1xx head is an `InvalidStatus` error, because a final response would still
be missing. A body for a HEAD request is `ResponseBodyNotAllowed`, and a 2xx head
for CONNECT is `TunnelUnavailable`. A head that was built for HEAD and states a
length is a `BodyLengthMismatch` for any other method, unless its status is 304.
In each case nothing is sent and the connection closes.

A connection is reused only after the whole request body has been read. The
request can also end a connection that the response head would keep: with the
`close` option, or as HTTP/1.0 without `keep-alive` or with a transfer coding. The
whole response is sent, the connection closes, and the outcome is `Closed`. A
completed response that closes sends close_notify and then discards what the
client still sends until the client closes, `control` expires or 1 MiB has arrived,
so that unread request bytes up to that size cannot cancel the response. The answer
to a refused request is protected in the same way.

Any other failed call that consumed the connection closes it at once with
close_notify, unless the TLS stream has failed itself, and returns the original
error. `abort()` closes without close_notify, which tells the client that the
response is incomplete. `Server.shutdown(deadline)` stops accepting and returns a
`Drain` that finishes started responses as in the plain server. After its response a
client gets a tenth of the time that is left to close, so the other responses keep
theirs.

## HTTP/2 Server

`std.net.http.http2` serves one HTTP/2 connection (RFC 9113, RFC 7541) on a TLS stream
that the program has accepted with `std.net.tls.stream`. `protocols()` is the ALPN list
of a server that speaks only HTTP/2; with a longer list the program looks at
`Stream.protocolIs` first. The next section has a listener for HTTP/1.1 and HTTP/2.
`Options.accept(channel)` consumes the stream and returns a
`Server` without waiting. A stream without the protocol `h2` gives `Local(120)`, which
the client gets as an alert, and options outside their limits `InvalidOptions`; both
close the stream. There is no push, extended CONNECT, priority among the responses, or
HTTP/2 without TLS.

`Server.next(control)` sends, receives and returns the next `Event`. No other call
waits, and only `next` and `close` use the transport. So neither side can stop the
other, and a slow request delays no other one. The news of the client and the events for
which it has to do nothing, because a program has left content or has room to write
again, take turns: a new request, a reset and PING wait for a few events at most, however
much there is to read and to write. In one round `next` sends about 65,536 octets and
takes up to as many, so that a client that gives credit in many small records holds up
nothing that it sends after them. `TimedOut`, `Cancelled` and `Deadline` leave the
connection usable. Everything that ends the connection makes the last event,
`Stopped` with its reason: `Finished` after the last request, `Peer` or `Local` with the
error code of the side that has ended it, `Stalled`, or `Transport` with the failure.
Every later call of `next` returns `Closed`. `next` waits for one connection only. A
program with several gives each of them a deadline in the past, which makes one round
without waiting, until none has news, and then lets one of them wait for a few
milliseconds. That is the longest delay for the others.

A program answers requests as with `std.net.http.http3`. The events `Request`,
`Readable`, `Writable` and `Cancelled` and the calls `respond`, `begin`, `write`,
`finish`, `finishWith`, `read`, `trailers`, `keepContent`, `cancel` and `active` mean
what the section HTTP/3 Server says, with the error codes of `std.net.http.http2.frame`.
The heads and trailer sections are those of `std.net.http.http3.message`. A `RequestId`
counts for its connection only. A request with a malformed head gets the status 400 and
one with a header section above the limits in `fields` the status 431; the program
learns of neither.

`core.Limits` bounds what one client can make the server hold. A client may have
`maxStreams` requests open, 100 by default; more are refused with REFUSED_STREAM, which
says that they were not processed. It may send `streamWindow` octets of content for each
request and `connectionWindow` for all of them ahead of the program, and gets credit for
more as the program reads. A request whose content the program does not read keeps its
part of the common window. After `Pending`, and after `Data` when there is more, `read`
is followed by a `Readable` event, so the program can read once or as often as it wants
for each event. Only a read of 0 octets returns `Data(0)` and asks for no event: a
program without room reads again when it has some. The windows can be as small as one
octet, which costs a round trip for each octet. `write` takes `streamSendBuffer` octets
for each response and
`connectionSendBuffer` for all of them ahead of the client, but 16,384 for each one
whatever the others hold. The defaults are 262,144 for one request and 1,048,576 for the
connection.

`stallTimeout`, 60 seconds by default, limits how long a request waits for its client:
for the next piece of content that the program wants, and for room for more of the
response. The time that the program needs does not count, nor does the time in which the
client sends or takes something of other requests, or can send nothing because the
program does not read them. Only a client that takes other responses but gives one no
room keeps that one waiting. A tunnel has no such limit. A client that takes nothing of
the whole connection for so long loses it. The transport tells progress only in steps that
can be larger than 100,000 octets, so a short time also ends slow connections that still
move. A client that keeps the server busy without a use loses the connection with
ENHANCE_YOUR_CALM: by requests that it resets or that are wrong, by frames that change
nothing, or by questions whose answers it does not take. A client that reads slowly may
give credit back in steps of any size, and what it has sent for a request before it
learned that the server has given it up is no burden either.

`ping()` asks whether the client is there, and `PingAck` tells that it has answered. It
returns false while an earlier question is open. `shutdown(deadline)` accepts no more
requests as soon as the client knows it, at the latest after two seconds. The connection
ends after the last response, at the latest at the deadline. The server then waits up to
30 seconds, but not beyond the deadline and only 5 seconds without a sign of the client,
until the client closes, because an earlier close can destroy what it has not read yet.
`close()` ends the connection at once, and open requests are lost.

## HTTP/1.1 and HTTP/2 on One Port

`std.net.http.negotiated_server` has one listener for both versions over TLS 1.3, and
each client chooses with ALPN in the handshake (RFC 7301). `options(listener, identity,
requestLimits)` returns the `Options`: the address, the TLS identity, the limits of a
request head of HTTP/1.1, the `http2.Options`, and in `alpn` what happens to a client
that names no protocol. `Options.listen()` returns the `Server`. Limits of HTTP/2 that
are out of range give `InvalidOptions` there.

The server selects `h2` when a client offers both, in whichever order, and `http/1.1`
when it offers only that. A client that offers only other protocols gets the alert
no_application_protocol. One without ALPN is served as HTTP/1.1, which is the default
`AlpnPolicy.AllowAbsent`, or gets the same alert under `Require`. HTTP/2 without TLS and
the change of a connection by `Upgrade` do not exist.

`Server.accept(control)` returns a `Pending` as with the HTTPS server, and
`Server.handshake(pending, control)` a `Connection`: `Http1` with a `Connection` of
`std.net.http.secure_server`, or `Http2` with a `Server` of `std.net.http.http2`. From
then on the rules of that module apply. The requests of the two have different
interfaces. A client that then speaks the other version breaks the rules of the one that
it has selected: HTTP/1.1 answers the preface of HTTP/2 with 400, and HTTP/2 ends the
connection with PROTOCOL_ERROR. The errors are those of `std.net.http.secure_server`.

No call serves more than one connection, but `accept` and `handshake` only borrow the
server. A program that serves several clients at the same time shares it among the
callbacks of `parallel`, each of which repeats `accept`, `handshake` and the loop of the
connection. In this sample, `single` and `multiplexed` are the loops of the two versions,
`rules` has what they need, and `controlAfter` makes an `IoControl` whose deadline comes
after some milliseconds. `scripts/probes/https-negotiation` has the whole program:

```sollang
# The handshake, and then the loop for the version that the client has chosen.
talk pending: move secure.Pending, service: ref negotiated.Server, rules: ref Rules -> Unit uses Network, Random, Clock, Console {
    controlAfter(rules.case.waitMillis) -> when {
        Ok(value) { value }
        Err(_) { return }
    } => control
    service -> handshake(pending, control) => outcome
    outcome -> when {
        Ok(value) { value }
        Err(error) {
            sayError("refused", error)
            return
        }
    } => connection
    connection -> when {
        Http1(link) { single(rules, link) }
        Http2(link) { multiplexed(rules, link) }
    }
}

# Serves one client after the other until `end`, and returns their number.
serve worker: Int, service: ref negotiated.Server, rules: ref Rules, end: client.IoControl -> Int uses Network, Random, Clock, Console {
    0 => served!
    true -> while {
        service -> accept(end) -> when {
            Ok(value) { value }
            # The time is over, or the listener has failed.
            Err(_) { served! -> return }
        } => pending
        talk(pending, service, rules)
        served! + 1 => served!
    }
    served!
}
```

```sollang
workers -> parallel worker { worker -> serve(service, rules, end) } => served
# No worker uses the server any more.
service -> close
```

The callback has to be one call that starts with the item, and the other arguments have
to be names. A callback of another form can compile as well, but it serves one client
after the other, so a silent client stops all others until its deadline. The call has to
return a value, such as the number of its connections: `parallel` returns the array of
these results, which the program has to bind.

There are as many connections at the same time as workers, for whose number `main` asks
`limitParallelWorkers`. A client that is slow in the handshake or idle between two
requests holds its worker until the deadline of the call that waits for it, so these
deadlines decide how long the next client can wait when all workers are taken. One
worker can also serve several connections of HTTP/2 in turns with `next`; HTTP/1.1 has
no call that only looks.

`shutdown(deadline)` stops accepting and returns the `Drain` of the HTTPS server, which
finishes started responses of HTTP/1.1. A connection of HTTP/2 ends with its own
`shutdown(deadline)`. `close()` only stops accepting.

Both calls consume the server. The callbacks of `parallel` share it, so none of them may
do that, and such a program stops accepting only when all callbacks have returned. Then
no connection is left, and the `Drain` has nothing to finish. The `Drain` is for a
program that holds several open connections in one worker. Nothing can stop a callback
from outside, and a callback cannot change a value that another one reads. A worker
learns that it should end from the clock, as with `end` in the sample, or from another
socket. If it also looks there between two requests, it ends its connection itself:
HTTP/2 with `shutdown(deadline)`, and HTTP/1.1 with a response in the mode `Close`.

## HTTP/2 Client

`std.net.http.http2.client` sends many requests at the same time over one TLS stream
that the program has connected with `std.net.tls.stream` and `protocols()`.
`options(authority)` names the server of all requests: a host, with a port unless it is
443. The TLS stream has to have proven this host. `Options.connect(channel)` consumes
the stream and returns a `Client` without waiting. An authority that no request can have
and options outside their limits give `InvalidOptions` and a stream without `h2`
`Local(120)`; both close the stream. The client opens no connections, keeps no pool,
follows no redirects and repeats no request. Push is refused.

`request(method, target, contentLength)` starts the head of a request and
`tunnel(target)` that of a CONNECT request. `RequestWriter.field` adds fields, and
`finish` returns the head. `send(head, content)` takes a complete request and copies its
content, so large content belongs into `write`. `begin(head)` takes a request whose
content follows with `write`; it ends with `finish` or `finishWith`, which every such
request needs, whether its response has come or not, unless it is given up with
`cancel(id, code)`. All of them return at once, and
nothing leaves before the next call of `next`. `Busy` means that the server or
`maxStreams` permits no further request now, and an `Openable` event follows. `Leaving`
means that no request begins on this connection any more. `Unwanted` from `write` or
`finish` means that the server wants no more content; its response still arrives.

`next(control)` serves the connection as that of the server does. `Interim` has a
response with a status from 100 to 199, after which another one follows, and `Reply` the
response itself. `read` returns its content for every method and status, so the program
reads each response until `End` or gives the request up with `cancel`, after which no
event of this request comes. A code that does not fit into a frame counts as that of a
cancelled request. After `Pending`, and after `Data` when there is more, a `Readable`
event follows, so the program can read once or as often as it wants for each event, but
not after a read of 0 octets.
`trailers` returns the trailer section after `End`, once, until the next call of `next`.
`Stopped` is the last event. A program that reads at `Reply` and once for each
`Readable` has got every complete response before it, whoever has ended the connection,
and what is left of a complete one can still be read afterwards.

A request that ends early makes one `Cancelled` event, its last one. The cause
`Unprocessed` says that the server has not processed the request, so any method may be
sent again over another connection. A request of which nothing had left when the
connection ended has this cause too. After `Disconnected` the server may have processed
it. `Reset` has the error code of the server; 13 asks for HTTP/1.1 instead. `Malformed`
stands for a response that breaks a rule of HTTP, and what was read of it must not be
used. `TooLarge` stands for a head or trailer section above the limits in `fields`, for
more than `maxInterim` interim responses, or for interim responses whose heads are
larger than `fields.maxSectionBytes` together. By default a section has room for 65,536
octets, of which each field counts 32 at least, and for all fields that fit into them.
`GoAway` tells that the server takes no more requests. Those that it has begun go on,
and the others end as `Unprocessed`, also those that have not left yet.

At first the window of the connection has room for `maxStreams` times `streamWindow`
octets, about 26 MB with the defaults, so a response that the program does not read
stops no other one. A program that changes one of these numbers has to provide for that
again. `stallTimeout`, `ping` and `close` work as for the server; the timeout limits the
wait for room for the content of a request, and after the whole request was sent the
wait for its response. So a program that needs a limit for one silent request beside
busy ones cancels it by its own clock. `shutdown(deadline)` begins
no more requests and ends the connection when the open ones are over, at the latest at
the deadline.

The two modules share parts without input or output. `std.net.http.http2.core` holds the
rules of one connection for either side, `connection` joins them to a TLS stream and the
clock, `frame` writes and checks frames, and `hpack` reads and writes field sections.
The decoder keeps a table of 4,096 octets, and the encoder uses no dynamic table. No
received octet stops the program in any of them.

## QUIC Server

`std.net.quic.server` accepts QUIC version 1 and 2 connections (RFC 9000, RFC
9001, RFC 9002, RFC 9369) on one UDP socket. `options(endpoint, identity,
protocols)` returns `Options` with the usual limits of web servers, and
`Options.listen()` binds the socket. The identity is a `std.net.tls.server`
identity. A client has to offer one of `protocols` with ALPN. There is no 0-RTT
data, session resumption, preferred address, DATAGRAM frame or ECN mark, and the
server sends datagrams of at most 1,200 bytes. It protects packets only with
AES-128-GCM, which every implementation of TLS 1.3 has.

One thread serves all connections. `Server.next(control)` sends, receives, repeats
packets and runs timers until something has happened, and returns it as an `Event`.
No other call waits, so a program that works for a long time between two calls of
`next` delays all of its clients. The next call then catches up first: it receives for
up to half of the time that the program was away, for at least 5 and at most 100
milliseconds, before it returns an event. With a deadline in the past `next` serves
without waiting. `TimedOut`, `Cancelled` and a socket error leave the server usable.
`flush()` sends what can leave at once, for a program that has to work before its
next call.

A `Peer` names one connection and a `StreamId` one of its streams. A name may outlive
its connection: `read` then returns `Unknown`, `write` returns `Closed`, and the other
calls do nothing. `Peer.place()` is below `maxConnections` and different for all
connections of the moment, so a program can keep its own state in an array.
`Established` is the first event of a connection and `Closed` the last one. After
`Readable` the program calls `read(from, output, maxBytes)` until it returns something
else than `Data`, because the event comes again only after more has arrived. What had
arrived before the client or the idle timeout ended the connection makes its `Readable`
events before `Closed`; what the program has not read when `next` returns `Closed` is
gone. `write(to, bytes, start, length)` takes what the send buffers have room for, and a
`Writable` event follows when it did not take everything. `openStream` returns `None`
while the client allows no more streams, and an `Openable` event follows when it does.
`finish`, `reset` and `stopSending` end a direction. `awaitDelivery` asks for a
`Delivered` event once the client has acknowledged everything that was written until
then. The kinds of events of one connection take turns, so a client that never stops
sending keeps none from the program.

`findStalled(peer, limit, least, output)` serves a time limit for clients that take
nothing. Each call is a round for every stream with bytes that the client has not
acknowledged, unless they only wait for their turn: a stream that has not used up its
own credit has no round when the client has let all streams together go on by at least
`least` bytes, with acknowledgments or with credit for the connection. Smaller steps add
up over the calls. The count of a stream begins again whenever there is no round for it,
and with new credit for it. The streams that have waited for more than `limit` rounds
are appended to `output`. For a limit on clients that send nothing,
`received(peer, bidirectional)` is the number of bytes that have arrived on all streams
of one kind, without those behind a gap and those of streams that the program has asked
to stop. `isWindowFull(peer)` tells that the client can send nothing before the program
reads: bytes that the program can read have used up the credit of the connection. When
bytes behind a gap have a part in that, the client itself has to go on.

`streams.Limits` fixes the receive windows and send buffers. They do not grow by
themselves. A client can upload at most `streamWindow` bytes in one round trip, which
with the default of 262,144 bytes is 2.6 MB per second for a round trip of a tenth of a
second. `connectionSendBuffer` holds what the client has not acknowledged yet on all
streams, so it limits how much can be under way: with the default of 1,048,576 bytes 10
MB per second for the same round trip. `streamSendBuffer` limits only what waits in one
stream and was not sent yet. Larger values cost memory, because one client can make the
server use up to four times `connectionWindow` for what it sends and
`connectionSendBuffer` for what it does not take, together 5 MiB with the defaults. The
other state of a connection has fixed limits, whatever the client sends.

Until a client has proven its address, at most three times the bytes that came from it
go to it. With `retryAfter` unfinished handshakes a new client first has to prove its
address with a Retry packet. With `maxHandshakes` of them a client that has done so
takes the place of the one that began first, and with `maxConnections` connections new
clients are refused. If a connection has ended but its slot still holds a pending event
or a final packet, the server drops the new Initial without refusing it. The client can
retry when the server has delivered the event and released the slot.
`handshakeTimeout` ends a handshake for which the client has sent nothing for so long,
or that is not complete after three times as long. A connection survives a change of the
client's address once the client has answered at the new one (RFC 9000 section 9). The
loss detection, the NewReno congestion control and the pacing follow RFC 9002. On a path
that changes the order of packets, the limits after which a packet counts as lost grow
up to 128 later packets and two round trips, and a reduction of the window is taken back
when all packets that seemed lost have arrived. The keys are updated after
`keyUpdateAfter` packets. When no update is possible, the connection ends with
AEAD_LIMIT_REACHED before one key has protected more than 8,388,608 packets.

The answers of a server that is bound to `0.0.0.0` or `[::]` leave from the address
that the system chooses. A machine with several addresses therefore needs one server
for each of them. The server asks for a receive buffer of 4 MiB and forbids the
system to divide its datagrams.

`refuseClients()` refuses new connections, and `next` returns `Stopped` when the last
one is over. `closeConnection(peer, code)` ends a connection at once, and
`close(code)` tells the same to all clients and closes the socket. Data that a client
has not acknowledged can be lost with either. A client of an earlier run of the server
is told that its connection is gone when `secret` is the same in both runs.

The parts without input or output are modules of their own. `std.net.quic.core` joins
them to one connection for either side. None of them has a clock; calls take the time in
microseconds, and the largest `UInt64` means never. No received byte stops the program
in any of them.

`std.net.quic.protector` finds the packets of a datagram and protects and opens them. It
keeps the previous key for late packets after an update and counts the packets of one
key against the limits of RFC 9001 section 6.6. `frame_reader` reads the frames of a
payload as positions in it. `parameters` reads and writes the transport parameters of
either side. `retry` makes and checks address tokens and writes Retry, version
negotiation and stateless reset packets. `identifiers` holds the connection IDs of both
sides, and `paths` the addresses of the client.

`std.net.quic.streams` holds the streams of one connection: their data, flow control and
stream limits (RFC 9000 sections 2 to 4, 13.3 and 19). Frames of the peer go to the `on`
functions, which return a transport error code when the connection has to end.
`appendFrames` writes frames up to a length and lists what they carry, and
`onAcknowledged` and `onLost` report what became of them. `create` refuses a connection
window above 2^62 - 1, a stream window or send buffer above 2^30 and more than 65,536
open streams of one type with INTERNAL_ERROR. A stream keeps at most 1,024 separate
pieces behind missing bytes. MAX_STREAM_DATA follows after an eighth of the window, and
so does MAX_DATA. When the peer has less than that left, MAX_DATA follows as soon as it
allows as much again, but not for a few bytes at a time. So unread streams do not stop
the others while they leave a part of the window. A BLOCKED frame is sent once for each
value of a limit. A peer that has acknowledged new credit for a stream after it had used
up the old one, and has sent nothing on any stream since, gets one PING, because a
blocked `SSL_write` of OpenSSL can miss the credit and goes on only with the next packet.
A stream leaves the table when both directions are finished; one that
the peer has stopped before the program finished it stays until `write`, `finish` or
`reset` is called for it. `receive_buffer` and `send_buffer` hold the bytes of one
direction in a ring that grows with use and shrinks again.

`std.net.quic.recovery` keeps the packet numbers, received ranges, loss detection,
congestion window and pacing of one side of a connection (RFC 9002, RFC 9000 sections
12.3 and 13.2). Calls name the packet number space: 0 for Initial, 1 for Handshake and 2
for application data. `onReceived` notes a packet after its frames were processed, and
`mustAcknowledge`, `canAcknowledge` and `appendAck` produce ACK frames of at most 32
ranges. `onSent` keeps the `sent.Content` values of a packet, and `onAck` and
`onDeadline` return them as acknowledged or lost. `allowance` is 0 or enough for one
full datagram. The owner calls `onDeadline` once `deadline` has passed and repeats the
call while it lies in the past. `Probe.Space` asks for one or two packets that have to
be acknowledged, whatever the allowance is. An ACK of a number that was never sent is
PROTOCOL_VIOLATION.

## QUIC Client

`std.net.quic.client` connects to one QUIC server with version 1 or 2 (RFC 9000, RFC
9001, RFC 9002, RFC 9368, RFC 9369). Each client has its own UDP socket.
`options(peer, verifier, protocols)` returns `Options`, and `Options.connect(control)`
returns a `Client` once the server has proven its name with a certificate and the
handshake is complete. `verifier` is a `std.net.tls.client` verifier with the trusted
roots, the name or numeric address without brackets and port, and the time of day. The
server has to choose one of `protocols` with ALPN. By default the server may open no
bidirectional and 16 unidirectional streams, a connection without packets ends after 30
seconds, and a handshake for which the server has sent nothing ends after 10 seconds, or
after three times as long altogether. There is no 0-RTT data, session resumption,
DATAGRAM frame, ECN mark or change of the own address. Session tickets, address tokens
and a preferred address of the server are checked and ignored.

`Options.versions` lists the versions in the order of preference, each at most once. The
client begins with the first one. A server that prefers another one of the list changes
to it within the same handshake, and after a Version Negotiation packet the client
begins again with a version that both know. In each case the client checks that nobody
on the way has made the server choose a worse version. `Client.version()` returns the
result.

`connect` returns `InvalidOptions` for an empty, repeated or unknown version, a wrong
name, an empty list of protocols, the port 0, a peer whose address is of another family
than `local`, a `handshakeTimeout` or `keyUpdateAfter` of zero, and limits that
`streams.Limits` does not permit. `Socket` tells that the system has no way to the
server, and `Closed` that the handshake has failed. When `control` ends first, the
server is told, and the error is `TimedOut` or `Cancelled`. A server that does not
answer gives the cause `HandshakeTimeout`; messages of the network that a port is closed
are not trusted. An error that the client has found gives `LocalTransport` with a
transport code. The codes from 0x100 to 0x1ff are 0x100 plus the TLS alert, for example
0x12a for a certificate that is not accepted and 0x178 for a server that has chosen no
application protocol.

One thread serves the connection, as with the server. `Client.next(control)` sends,
receives, repeats packets and runs timers until something has happened, and returns it
as an event of `std.net.quic.core`. Apart from `connect`, `deliver` and, for a full
socket, `close`, no other call waits, so a program that works for a long time between
two calls of `next` delays the connection. The next call then catches up as that of the
server does. What the program writes, and the credit for what it reads, leave with the
next call of `next`; `flush()` sends what can leave at once. With a deadline in the past
`next` serves without waiting. `TimedOut`, `Cancelled` and a socket error leave the
client usable.

`read`, `write`, `finish`, `reset`, `stopSending`, `awaitDelivery` and the events
`Readable`, `Writable` and `Delivered` work as for the server, with the ID of a stream
in the place of a `StreamId`. The first event of a stream that the server has opened is
a `Readable`. `openStream(bidirectional)` returns `None` while the server allows no more
streams, and an `Openable` event follows when it does; `openableStreams` tells how many
it allows now. `findStalled(limit, least, output)`, `received(bidirectional)` and
`isWindowFull()` work as for the server. `hasLeft(id)` tells whether a byte of a stream
has ever left, and `isAcknowledged(id)` whether the server has acknowledged every byte
that was written to it.
`setKeepAlive(true)` sends a PING when half of the idle timeout, the shorter one of both
sides, has passed without a packet that has to be acknowledged. The connection then goes
on as long as the server answers and the program calls `next` often enough.

`Closed` is the last event, and every later call of `next` returns the same ending as
`Error.Closed`. Its cause tells who ended the connection, and its code is that of the
CONNECTION_CLOSE frame. What had arrived before the server, the idle timeout or an error that the
client has found ended the connection is not lost: its `Readable` events come before
`Closed`, and `read` still returns it afterwards, then `Unknown` for a stream whose end
never came.

`closeConnection(code)` ends the connection and keeps the client: the next call of
`next` tells the server and returns `Closed` with the cause `LocalApplication`. No
`Readable` event comes any more, but data that has arrived can still be read.
`close(code)` ends the connection at once and closes the socket. An application code is
below 2^62. The server may lose what it has not acknowledged, also a reset or a request
to stop that was not sent yet. A program that needs its data delivered calls
`deliver(control)` before. It serves the connection until the server has acknowledged
everything that was written, finished or reset until then, returns false when the
connection has ended before, and keeps all events for `next`. What `write` has not taken
is not included. An acknowledgement comes from the QUIC side of the server, not from its
program. The one datagram with the close is not repeated, so a server that loses it
notices the end by its idle timeout.

`std.net.quic.initiator` holds the TLS handshake of the client without input or output.

## HTTP/3 Server

`std.net.http.http3` serves HTTP/3 (RFC 9114) with QPACK (RFC 9204) on this QUIC
server. `options(endpoint, identity)` and `Options.listen()` work as there, with the
application protocol `h3`. It uses no dynamic table for fields and offers no push,
extended CONNECT, datagram or priority among the responses of a connection. The
library's servers do not announce HTTP/3 with Alt-Svc by themselves.

`Server.next(control)` serves all clients and returns the next `Event`; no other call
waits. A `Request` event has the complete head of a request and its `RequestId`, which
may outlive the request. The program answers now or later, and other requests go on
meanwhile. It has to refuse a request for an authority that is not its own with the
status 421. `active()` is the number of requests that are not over, each counted from
the first octets of its head.

`Request.response(status, contentLength)` starts the head of a response, `field` adds a
field, and `finish` returns the head. `respond(id, head, content)` sends a complete
response. It copies the content and keeps it until the client takes it, whatever the
limits say, so large content belongs into `write`. `begin`, `write` and `finish` send a
response in parts: `write` returns how many bytes it took, and a `Writable` event
follows when that was not everything. `begin` also sends interim responses. A `date`
field is added to every final head without one. `finishWith(id, trailers)` ends a
response with the trailer section that `trailerSection()` starts; a tunnel has none and
gives `OutOfOrder`. For HEAD and for a status without content the client gets only the
head: `write` takes everything and sends nothing, and the response ends with `finish` as
usual. A program whose content has no end has to look at the method. A refused call
changes nothing. `WrongLength` stands for content of another length than the head
declares and `HeadTooLarge` for a section above the limit of the client, after which a
smaller one can be sent.

`read(id, output, maxBytes)` appends content that has arrived. After `Pending`, and
after `Data` when there is more, a `Readable` event follows, so the program can read
once or as often as it wants for each event. Requests of which it has read a part take
turns with everything else that the server has to do. `End` means that the content is
complete, and `trailers(id)` then returns the trailer section, once, until the response
is complete or, when it is already, until the next call of `next`. The interim response
100 is sent when the program first waits for the content of a client that expects it.
Content is checked against the declared length and the frame rules only when it is read
or discarded, so a program that answers before it has read everything can learn nothing
of an error in the rest.

A request that ends before the program is done with it makes one `Cancelled` event with
its `Cause`, which is the last event of this request. A malformed request ends alone,
with the code 0x10e. Host has to name the same server as :authority; the case of letters
and a default port that only one of them has make no difference. A header section above
the limits in `fields` gets the status 431. The whole connection ends in the cases for
which RFC 9114 or RFC 9204 demand it, and with H3_EXCESSIVE_LOAD when a client has sent
more than 4,096 elements without an effect since its last head or octet of content:
frames and streams of unknown types, streams that end inside their type, empty DATA
frames, GOAWAY and MAX_PUSH_ID frames that repeat the last one, and instructions of
QPACK except one Stream Cancellation for each request.

`stallTimeout`, 60 seconds by default, limits how long the server waits for a client: for
the rest of a head after its first octet, for the next piece of content that the program
wants, and for the client to take more of a response. The time that the program needs
does not count, nor does the time in which the client can send nothing because the
program does not read. A request may also have to wait for its turn. So its time begins
anew as long as the client sends or takes at least ten octets a second of other
requests, except in the middle of a head. The transport tells what a client has taken
only in steps that can be larger than 100,000 octets, so a short time also ends slow
connections that still move.

This is no limit for a whole request. A client that sends or takes a little of each one
from time to time, or ten octets a second of a single one, keeps all requests that it
may have open, 100 by default, with their buffers, for as long as it likes. A program
that does not want that gives them up with `cancel` by its own clock.

When a response is complete, content that was not read is discarded until it ends, at
most 1 MiB and two seconds, and then the client is asked to stop. `keepContent` lets
the program read it instead. When more than 15 of 16 places for connections are in use,
the server ends the one without a request that was not used for the longest time: at
once for a new client, and then one every two seconds that was unused for so long.

`shutdown(deadline)` accepts no more connections and requests. `next` serves the
requests that have arrived. Every connection ends half a second after the client has
acknowledged its last response, because browsers drop what their page has not read when
a connection ends. All of them end at the deadline at the latest, and `Stopped` is the
last event. `close()` ends all connections at once.

The modules `std.net.http.http3.frame`, `.qpack`, `.huffman`, `.message` and `.exchange`
hold the rules of HTTP/3 for either side. They have no input or output and build for
every target. `frame.requestReader(role, maxSectionBytes)` reads one request stream from
pieces of any size, as a `Server` the request and as a `Client` the response. It returns
one event at a time, never copies content, keeps at most one encoded section up to the
given limit and skips larger sections and unknown frame types. `frame.peerStreams(role)`
checks the unidirectional streams of the peer: one control stream that starts with
SETTINGS of at most 64 settings, and one QPACK stream of each kind. A push is refused in
both roles. A `frame.Failure` names the error code of RFC 9114 section 8.1 or RFC 9204
section 6 and tells whether it ends the connection or only the stream.
`exchange.receiver` and `exchange.sender` join these parts to the two messages of a
request stream: the owner appends what has arrived to `Receiver.input` and sends what is
in `Sender.output`.

`qpack.decode` accepts sections without references to a dynamic table. Its limits for
encoded octets, decoded size (name, value and 32 for each field) and number of fields
are checked before anything is stored. `qpack.appendField` marks the values of
`authorization`, `proxy-authorization`, `cookie` and `set-cookie` so that no proxy adds
them to a compression table.

`message.request`, `message.reply` and `message.trailers` apply RFC 9114 sections 4.1.2
to 4.4 to received sections; every violation is the stream error H3_MESSAGE_ERROR.
HTTP/2 uses the same rules with an error code of its own. Several cookie fields of one
section reach the program as one. A value may have octets that are not UTF-8: `value`
returns an error with their position, and `valueBytes` returns them. `reply` accepts
every status from 100 to 999 but 101. A declared length says nothing about the content
of a response to HEAD or with the status 1xx, 204, 205 or 304, and none counts for a
successful CONNECT. `message.requestWriter`, `message.response` and
`message.trailerWriter` write sections with names in lower case and refuse fields that
belong to the framing or the connection. A request has its host in :authority, so its
writer also refuses Host. `response` writes a status from 100 to 599 but 101 and tells
through its disposition whether content follows.

## HTTP/3 Client

`std.net.http.http3.client` sends many requests at the same time over one QUIC
connection of its own. `options(peer, verifier)` returns `Options` for the server at a
numeric endpoint. `verifier` names the host that the certificate has to prove, and
`Options.connect(control)` returns a `Client` once the QUIC client has completed the
handshake with the application protocol `h3`. `authority` is what the requests name as
their server: empty means the verified host with the port of `peer`, unless that is 443,
and any other host is refused, because its certificate was not checked. `InvalidOptions`
also stands for less than three unidirectional streams or any bidirectional stream of
the server, a stream window below 1,024 octets, a window of the connection that is
smaller than that of a stream, and a `maxStreams` below 1. A server that does not speak
`h3` gives the error `Closed` with the transport code 0x178. The client looks up no
names, keeps no pool, follows no redirects and repeats no request. For a server that
does not answer over UDP the caller goes on with another client. There is no dynamic
table for fields, push, extended CONNECT, datagram, 0-RTT or priority among the
requests.

`request(method, target, contentLength)` starts the head of a request and
`tunnel(target)` that of a CONNECT request. `RequestWriter.field` adds fields, and
`finish` returns the head. `send(head, content)` takes a complete request and copies its
content, so large content belongs into `write`. `begin(head)` takes a request whose
content follows with `write`; it ends with `finish` or `finishWith`, which every such
request needs, whether its response has come or not. All of them return at once, and
nothing leaves before the next call of `next`. `Busy` means that the server or
`maxStreams` permits no further request now, and an `Openable` event follows. `Leaving`
means that no request begins on this connection any more. `Unwanted` from `write` or
`finish` means that the server wants no more content; its response still arrives.
`HeadTooLarge` stands for a head above the limit that the server has announced, and
`WrongLength` for content of another length than the head declares. A refused call
changes nothing.

`next(control)` serves the connection and returns the next `Event`; no other call waits
or uses the socket. `TimedOut`, `Cancelled`, `Deadline` and `Socket` leave the client
usable, and a deadline in the past makes one round without waiting. `Interim` has a
response with a status from 100 to 199, after which another one follows, and `Reply` the
response itself. `read` returns its content for every method and status, so the program
reads each response until `End` or gives the request up with `cancel(id, code)`, after
which no event of this request comes. After `Pending`, and after `Data` when there is
more, a `Readable` event follows, so the program can read once or as often as it wants
for each event. `trailers` returns the trailer section after `End`, once, until the next
call of `next`. `Stopped` is the last event and has the reason. A program that reads at
`Reply` and once for each `Readable` has got every complete response before it, whoever
has ended the connection, and what is left of any response can still be read afterwards.
Every later call of `next` returns the same ending as `Error.Closed`.

A request that ends early makes one `Cancelled` event, its last one. The cause
`Unprocessed` says that the server has not processed the request, so any method may be
sent again over another connection. After `Disconnected` the server may have processed
it. `Reset` has the error code of the server; 272 asks for HTTP/1.1 instead. `Malformed`
stands for a response that breaks a rule of HTTP, and what was read of it must not be
used. It ends only its own request, unless RFC 9114 or RFC 9204 demand the end of the
connection. `TooLarge` stands for a head or trailer section above the limits in
`fields`, for more than `maxInterim` interim responses, or for interim responses whose
heads are larger than `fields.maxSectionBytes` together. `GoAway` tells that the server
takes no more requests. Those that it has begun go on, and the others end as
`Unprocessed`. The connection ends after the last of them. A response to a request of
which nothing has left ends the connection with H3_GENERAL_PROTOCOL_ERROR, and a server
that sends more than 4,096 elements without an effect, counted as those of a client,
ends it with H3_EXCESSIVE_LOAD. An `Openable` comes only when a request can begin: the
server permits another one, and fewer than `maxStreams` are open.

`maxStreams` is the number of requests at the same time, 100 by default. At first the
window of the connection has room for `maxStreams` times the window of a stream, about
26 MB with the defaults, so a response that the program does not read stops no other
one. A program that changes one of these numbers has to provide for that again. The
windows do not grow: a response arrives with at most 262,144 octets in one round trip by
default.

`stallTimeout`, 60 seconds by default, limits how long a request waits for the server:
for it to acknowledge more of the request, and after that for the response and for each
further piece of content that the program wants. The end is `Stalled`. The time that the
program needs does not count, nor does the time in which the server sends or takes at
least ten octets a second of other requests, or can send nothing because the program
does not read. So a program that needs a limit for one silent request beside busy ones,
or for a whole request, cancels it by its own clock. The transport tells what the server
has taken only in steps that can be larger than 100,000 octets, so a short time also
ends slow uploads that still move. The same time limits the wait for the last
acknowledgment after `GoAway` or `shutdown`. A tunnel has no such limit, and zero means
none at all. While a request is open the client keeps the connection alive with PING
frames.

`shutdown(deadline)` begins no more requests, sends GOAWAY and ends the connection when
the open requests are over and the server has acknowledged everything, at the latest at
the deadline. `close()` ends the connection at once with H3_NO_ERROR and closes the
socket. What the server has not acknowledged can be lost then, also the end of a
request.

## HTTP/1.1 Client Connection Pool

`std.net.Endpoint.connectWithin(duration)` establishes a TCP connection to a
numeric endpoint within a relative time budget. A zero duration returns
`TimedOut` before opening a socket. The runtime waits for a pending connect,
reads the socket's completion error, and restores blocking mode on success.
A failed connection attempt closes the socket.

`std.net.http.client.PoolOptions.open()` creates a synchronous pool with
explicit parsing, body, buffer, and idle-connection limits. Send an already
prepared request with `pool! -> send(endpoint, head, body)`. An idle connection
is eligible only when its numeric endpoint and the exact Host authority bytes
match the request. The numeric endpoint includes the port and, for IPv6, its
scope and flow information. Before an idle connection is used, the pool looks at
its socket without waiting. A connection that the server has closed, on which
data arrived without a request, or that has failed is closed, and the request
uses another one. `send`, `sendBefore` and `beginSend` of a `Client` make the same
check before every request, also before the first one. They report `PeerClosed`,
`UnexpectedResponseBytes` or the socket error and send nothing, so bytes that
arrived before a request are never taken as its response.

Every way to receive a response skips the interim (1xx) responses before the
final one. Each head must fit into `maxHeadBytes`. After 32 interim responses the
next one is `InformationalResponseUnsupported`, and so is 101, because no request
asks for an upgrade. The client sends the content of a request with
`Expect: 100-continue` without waiting, so the 100 response that the server may
send is skipped as well. Obsolete line folding in a response head is replaced by
spaces before the head is used. New connections send small segments at once
(`setNoDelay`), so the content of a request does not wait until the server has
acknowledged its head.

The caller owns the resulting exchange and response body. After draining the
body, pass its successful `finish()` outcome to `pool! -> retain(outcome)`.
A closed response contributes no idle connection. When capacity is full,
retaining a reusable connection closes the oldest idle connection. Zero
capacity closes returned connections immediately. Consuming `close()` closes
all idle connections. The idle limit applies to retained connections.
Operations that fail after a send return the error without replaying the
request.

The synchronous HTTP/1.1 client accepts an explicit
`std.net.http.client.IoControl` containing a system-monotonic `Deadline` and
an `std.io.async.Cancellation` value. Use
`options -> connectBefore(control)` to establish a connection and
`client -> sendBefore(head, content, control)` to bound the request write.
`pool! -> sendBefore(endpoint, head, content, control)` uses the same deadline
for any new connection and the request write. Cancellation or expiration
before checkout leaves idle connections in the pool. A controlled write uses
the remaining time for each bounded write and advances by the bytes actually
sent. A wait for the socket that makes no progress ends after 24 days, even when
the deadline is later. Success restores the previous socket write timeout. A
failure closes the transport without replaying the request. `sendBefore` of a
`Client` and of a `Pool` looks for an early answer while it sends content, by the
rules of the HTTPS client above, and does not send the rest of content that the
server refuses. `send` and `beginSend` do not look for one, so they can fail with a
socket error instead of returning such an answer.

Use
`exchange -> receiveBefore(control)` for the head and
`reader -> readIntoBefore(output!, control)` for a body read. A successful
body read returns `BodyRead`, which carries the reader for the next call
and its `progress`. Pass the same deadline to bound multiple reads.

A cancellation value with `requested: true` returns `Cancelled` before
waiting. An elapsed deadline returns `TimedOut`. A deadline from a
different clock returns `Deadline` with the clock error. The timed head
read uses the remaining time for each fragment. A process that Linux stops and
resumes during a controlled call goes on waiting for the remaining time.
Successful operations restore the socket's previous read timeout. A failed
operation consumes the exchange or reader and closes the transport. Pass the
same control to the connect, send, and receive operations to share one deadline.
Cancellation uses the supplied value and cannot interrupt a synchronous socket
call in flight.

To read a response head that can be cancelled while it waits, call
`exchange -> beginReceive(cancellation)`. It moves the exchange's transport to
an `std.io.socket.AsyncStream` and returns an `AsyncHeadReader`. A
cancellation value with `requested: true` returns `Cancelled` before the
conversion. Each `reader -> read() -> await` reads one fragment and returns
`AsyncHeadProgress.NeedMore(reader)` until the head is complete. It then
returns `Ready(AsyncResponse)`, which retains the head bytes, body policy, and
connection semantics. A peer that closes before the head is complete returns
`PeerClosed`. Cancelling the task while a read is parked consumes the reader.
Its stream and buffers are released after the native completion drains.

`client -> beginSend(head, content, cancellation)` consumes the client,
request head, and content array. It applies the same request checks as
`send` and returns `Cancelled` before starting I/O if cancellation was already
requested. Each `writer -> write() -> await` submits one bounded range of the
head or body. `AsyncWriteProgress.NeedMore(writer)` carries the remaining
work, and `Ready(reader)` carries the response head reader after all bytes
are sent. The writer continues from the actual transferred byte count and
skips empty content. Close an idle writer with `writer -> close`.

`response -> openBody(bufferBytes)` consumes the `AsyncResponse` into an
`AsyncBodyReader`. The positive buffer size specifies the minimum receive
buffer size. The reader reuses the head backing bytes and decodes any
over-read body bytes before submitting a socket read. Each
`reader -> read(output) -> await` consumes the reader and the output array.
`AsyncBodyRead` returns both owners and the shared decoder's progress. It
appends decoded bytes to the output, reports EOF as completion for
close-delimited bodies, and returns `PeerClosed` for premature EOF in a
framed body. Close the reader with `reader -> close` when finished.

While a write or body read is pending, its Task owns the operation, stream,
and buffers. Cancelling the Task consumes those owners and closes the
connection after the native completion drains. The async transport path
never retransmits request bytes and does not return a connection to the pool.

`std.net.http.redirect` decides redirects as a separate pure policy; the
client never follows one implicitly. `policy -> decide(base, method, status,
location, hop)` returns `Final` for statuses other than 301, 302, 303, 307,
and 308, `Refuse(Refusal)` for a rejected Location, or `Follow(RedirectStep)`.
`Base` names the current scheme, authority, and origin-form target. The step
borrows that base and the Location text; its next target is `pathPrefix`
followed by `pathSuffix`, without the fragment. Relative references merge with
the base directory, a query-only reference keeps the base path, and a reference
that has only a fragment keeps the whole base target.

- `hop` must not be negative and must be below `maxHops`; the returned step
  carries `hop + 1`.
- 303 changes the method to `GET` unless it is `HEAD`; 301 and 302 change only
  `POST` to `GET`; 307 and 308 preserve it. `dropsBody` reports the change.
- Location must be visible ASCII. Userinfo, `.` or `..` path segments, an
  authority without a host, and schemes other than `http` and `https` are
  refused, not normalized.
- An HTTPS to HTTP step is refused unless `allowSchemeDowngrade` is set. A
  different scheme or authority, ignoring ASCII case and an explicit default
  port, is refused unless `allowCrossOrigin` is set. A cross-origin step sets
  `dropsCredentials`; the caller removes Authorization, Cookie, and similar
  fields before sending it.

`std.net.http.content` decodes an RFC 9110 content coding as a separate
explicit policy; the client never decodes a body implicitly. A
`DecodingPolicy` names `maxEncodedBytes`, `maxDecodedBytes`,
`maxExpansionRatio`, `maxWindowBytes`, and which of gzip, br, and zstd it
accepts. `acceptEncoding` returns the matching Accept-Encoding field value.
`policy -> coding(value)` selects one Content-Encoding value: empty list elements
are ignored, a value without a coding is `Identity`, tokens compare ASCII
case-insensitively, and `x-gzip` is `Gzip`. More than one coding, a parameter, an
unknown token, or a coding the policy does not accept is refused; stacked codings
are never unwrapped.

- `policy -> decoder(coding)` returns an affine `ContentDecoder` that owns only
  the selected codec state.
- `write(input)` refuses input past `maxEncodedBytes` before buffering or
  decoding it.
- Consuming `finish(output)` appends the decoded body and returns its length
  only after the codec succeeds, the length is within `maxDecodedBytes`, and,
  for a compressed coding, the length is at most `maxExpansionRatio` times the
  encoded length. A failure leaves `output` unchanged and reports
  `EncodedLimitExceeded`, `DecodedLimitExceeded`, `ExpansionRatioExceeded`, or
  the wrapped codec error.

## Numeric Expressions

Numeric expressions use stable, fixed-width primitives:

```sollang
Int8(20) + Int8(22) => small
Float32(1.5) * Float32(2.0) => scaled
```

Numeric rules:

- Decimal integer literals default to `Int`, which is always `Int32`.
- When a destination integer type is known from an argument, return, `when`
  arm, struct initializer, indexed element assignment, or direct/projected field assignment, an integer
  literal is checked and lowered as that exact destination type. This is
  contextual typing, not implicit widening or narrowing of a typed value.
- Fractional or exponent literals default to `Float`, which is always
  IEEE-754 `Float32`.
  Unary negation preserves that floating width and IEEE-754 signed zero,
  including in function arguments, control conditions, and interpolation.
- Explicit widths are `Int8/16/32/64`, `UInt8/16/32/64`, and `Float32/64`.
- Constructor-like conversions such as `Int8(value)` and `Float32(value)` are
  explicit. Literal range failures are compile errors and runtime integer
  narrowing performs a bounds check.
- `sys.float.bits32` and `bits64` expose the IEEE 754 bit patterns of
  `Float32` and `Float64` as `UInt32` and `UInt64`. The corresponding
  `fromBits32` and `fromBits64` require those exact unsigned widths and
  preserve every bit, including the sign of zero and NaN payloads.
  These effect-free operations lower to a scalar LLVM `bitcast`.
- Binary arithmetic requires equal numeric operand types; Sollang does not
  silently widen, narrow, or change signedness. `%` is integer-only and unary
  `-` rejects unsigned values. `CodePoint` requires an explicit conversion to
  `UInt32` before binary arithmetic. Both operands are inferred before checking
  the left operand's arithmetic domain, then the right operand's type equality.
  An invalid left domain is diagnosed at that operand's expression location.
  For a direct or additional argument with a known declared integer input type,
  or an array element with a known integer element type, arithmetic operands
  instead receive that expected type recursively. Numeric
  literals adopt it; independently typed operands retain their own type. An
  incompatible operand reports the expected type at that operand. An operand
  inference or literal-range failure precedes validation of its enclosing
  arithmetic operation. A primary flow source is inferred before call argument
  validation. A generic argument uses only context known before its inference.
  An ordinary scalar function return annotation alone does not supply this
  recursive arithmetic context.
- `*`, `/`, and `%` bind tighter than `+` and `-`; operators are
  left-associative.
- Integer bindings can be interpolated using invariant decimal display.
- `Long` aliases `Int64` and `Double` aliases `Float64`; the exact-width names
  remain available when representation should be explicit. Semantic type
  diagnostics display these types as `Long` and `Double`, and display
  `Float32` as `Float`, regardless of which accepted spelling appears in source.
- `Size` and `UIntSize` use the target pointer width: 64 bits on the current
  Windows/Linux x64 targets and 32 bits on wasm32. `Size` is signed for offsets
  and differences; `UIntSize` is unsigned for byte counts and capacities.
  Literal range checks, explicit conversions, aggregate layout, and LLVM
  function ABI all use that target width. Ordinary `Int` remains `Int32` on
  every target.

## Struct Field Visibility And Nested Structs

Struct fields are private to their declaring logical module unless the field
itself is marked `public`:

```sollang
public struct StreamCount {
    raw: UInt64
}

public struct Point {
    public x: Int
    public y: Int
}
```

The nominal type and its public functions or inherent methods remain visible
through imports. All source fragments with the same namespace belong to one
logical module, so a factory and an `impl` may directly access private fields
from different files. Outside that module, a struct literal is valid only when
every field needed to construct the value is public. Reading or writing a field
requires that exact field to be public. Private-field misuse is rejected before
LLVM, and the diagnostic directs the caller to a public factory or public
instance method. The check follows the resolved nominal owner through inferred
member chains, so `wrapper.inner.secret` cannot bypass a private `secret` field
merely because the caller did not spell `Inner`.

Field visibility has no runtime representation. Private and public fields use
the same inline layout, calling convention, ownership, and direct projection.
Visibility must not introduce a heap wrapper, object header, dynamic dispatch,
hidden copy, or retained validation result. Fixture 1391 fixes same-module and
public-field access plus the one-`UInt64` case as one LLVM aggregate with direct
`insertvalue` and `extractvalue`; fixtures 1392, 1393, and the historical
`opaque-struct-*` diagnostic identifiers fix the self-host and private-field
boundary. The obsolete `opaque` struct modifier is rejected by the grammar.

Struct declarations may contain helper struct declarations:

```sollang
struct Parser {
    struct Cursor {
        offset: Int
    }

    cursor: Cursor
}
```

The nested type is nominally `Parser.Cursor` but `Parser` fields and
`impl Parser` bodies resolve the short name `Cursor`. A nested struct is private
to its declaring struct by default. Prefixing the nested declaration with
`public` exposes the qualified name to other code. Layout, initialization,
ownership, recursive drop, and value-cycle checks are identical to top-level
structs.

## Generic Delimiters And Result Propagation

Generic type and compile-time value parameters use `<...>`:

```sollang
Option<Int>
Result<Int, Text>
identity<T> value: T -> T => value
values -> fixedLength<3>
```

`[]` is reserved for arrays, indexing, and collection expansion. The former
generic square-bracket spelling is not accepted.

Generic call inference uses one environment across the primary and additional
arguments. That complete environment specializes the input, additional-input,
and return types before the call result is bound or read by a later expression.
A helper called inside a generic body uses the caller's type environment for
its result, dependent bindings, and indexed element types before that body is
specialized. Bounded array elements and bounded dictionary values follow the
same rule; the helper's own type parameter cannot remain in the caller's body.
A provisional inferred binding type containing generic parameters commits the
concrete producer type before it becomes a mutable storage contract. Once that
contract is concrete, later normalization preserves its type.
An explicit flow type argument seeds the environment before the primary input.
When preceding inputs determine an additional parameter's concrete numeric
type, its numeric literal or value-if branch literals use that context before
further inference and range checking. Return typing uses this same context.
A conflicting actual type reports the declared type parameter and its first
and conflicting actual types at the conflicting argument. The failed call has
no valid result from which to report additional consumer errors.

Inherent methods may declare method-scoped generic parameters after the method
name and before the colon: `identity<T>: self, value: T -> T => value` inside
an `impl` block. A trailing `where` clause supplies constraints. Infer these
parameters from the matching inputs, preserving the receiver's owner type and
keeping different instantiations separate. Managed compilation supports this
surface. Native direct calls publish separate concrete function bodies and
call signatures for ordinary functions and inherent methods, preserving
receiver ownership and method scope. Direct trait-constraint calls in a concrete
body resolve against both the requested trait and receiver type. Managed nested
generic helper calls preserve distinct type instantiations. Native nested helper
calls and recursive calls preserve concrete integer and Text specializations
and reuse identical instantiations. Other recursive type shapes
require further target verification.
Parsing alone does not establish target support.

An inherent method may also declare a typed block role. Unqualified block-call
syntax resolves the exact nominal type of the flowed receiver before considering
a top-level block function with the same name. An explicit qualified owner must
match that receiver and never falls back by stripping the qualifier. `self`
selects the method only; it does not infer a method type parameter or replace
the declared callback role. For `block item: ref T`, infer `T` from the matching
explicit method arguments and borrow the yielded element as `ref T`.
Namespace qualification of an ordinary block function selects its exact name
without asserting a `self` receiver. Its generic input remains subject to the
ordinary declared-input and callback-role specialization rules.

Flow-call method lookup uses the exact nominal type of the immediate receiver,
including the result of a preceding call in the same chain. An imported
inherent method is eligible only when its `impl` header names that receiver
type. Qualified types mentioned inside method parameters or results do not
change the `impl` owner and cannot override an otherwise valid lexical function.
For a qualified struct literal used directly as a flow receiver, its leading
type path selects the owner. Qualified paths inside field initializers cannot
replace that receiver or its method result type.

Postfix `?` applies only to `Result<T, E>`. On `Ok`, its expression value is the
success payload. On `Err`, it returns `Result<U, E>.Err(error)` from the nearest
enclosing Result-returning function after deterministic local cleanup. Error
types must match exactly. An owned Result may be propagated when the operand is
a fresh temporary or the function's explicit `move Result<T, E>` input. A named
non-move owned Result is rejected instead of being copied.
A readonly `ref Result<T, E>` reads the same success and error types. Propagation
may copy its payload only when it contains no owned storage; borrowing the
Result does not authorize transferring its backing or resource ownership.
The postfix applies to a complete value-flow expression as well as to its
source, so `owner -> fallibleTransform?` propagates the target Result without
an intermediate binding. If the target consumes an owned source, both the
success and propagated-error paths transfer that source exactly once.
A propagation suffix belongs to the flow prefix ending at its `?` token.
Later targets consume that prefix's successful payload; they do not acquire
another propagation merely because their source contains the same `?`.
Inside interpolation, a field access after `?` uses the `Ok` payload type only
after the Result and enclosing function error types are validated. If `?` is
invalid, report its propagation error before field display eligibility.
For a semantically resolved propagation, the successful payload type also
participates in interpolation displayability and enclosing unary, binary or
conversion inference before Typed IR lowering. Invalid propagation does not
supply a successful payload type to those consumers.

An enum-pattern payload containing owned storage is a borrow unless the match
subject itself is a named owner or a fresh owned temporary. Re-wrapping a
borrowed payload in an owned aggregate, or passing it to a `move` input, is a
semantic error rather than an implicit pointer copy.
Returning a borrowed payload as an owning arm result is also rejected, including
inside an unused function declaration. Result checks preserve transfer authority
from named owners, fresh owned temporaries and explicitly moved inputs.
When a field projection would transfer storage from a borrowed owner into an
owned result, the diagnostic identifies the borrowed owner.
The transferable case also permits `Ok(payload) { payload => owner!; ... }`:
this creates a new mutable owner by one explicit move, not a copy or a wholesale
replacement of an existing mutable container. The old payload and consumed
subject cannot subsequently be reused. A borrowed subject grants no such
transfer authority, including through a nested match or shadowed binding.
When an arm terminates, an owned payload extracted from a fresh or consumed
subject participates in that terminating cleanup even though continuing arms
treat the binding as a borrow until an explicit transfer. A genuinely borrowed
subject remains excluded from payload cleanup and is released only by its owner.
When an owned payload becomes the subject of a nested match, its exact cleanup
obligation grants the nested match transfer authority. An actual inner transfer
discharges the outer obligation and transfers cleanup to the inner owner once;
the outer arm must not release the transferred backing again. A borrowed local
view alone does not grant this authority.
Binding a directly named owned payload to a new local transfers its cleanup
obligation to that local. A fixed-storage value copy preserves the source
obligation instead. Both compilers record this distinction before arm cleanup.
Continuing control-flow branches compare the same ownership transfers whether
an owner enters a `move` parameter or owned container storage. A terminal
container insertion counts as a transfer of its inserted owner; the mutable
container receiver remains borrowed. Mixing a transfer with a continuing path
that retains the owner is rejected. A terminating path contributes no ownership
state to the continuation.
The same check applies to a discarded `Unit` expression at a function tail;
an inconsistent transfer is a semantic diagnostic before LLVM generation.
Function-return compatibility is checked first, so a mismatched declared
return type retains its return-type diagnostic before ownership joins.
The result of a terminal subject-control flow is the control's result, not
an earlier subject whose type happens to match the declared return type.
Matching a borrowed subject may therefore return a separately created owned
value without transferring the subject. Ownership escape checks follow the
canonical return value operand; a lexical sibling used to select that value
is not itself returned. This does not permit returning its borrowed payload.
Payload declarations and reads retain the semantic binding's canonical type.
When the subject is a readonly reference, variant lookup uses its underlying
enum; the match or enclosing function's result type cannot replace it.

The same transfer rule applies when an aggregate containing a borrowed owned
value enters owned container storage through `push`, `put`, heap insertion, or
set insertion. Fixed arrays count as owned storage in the current ABI. The
compiler must reject the borrowed form with an actionable move-or-copy repair
before LLVM emission. An owning enum constructor applies this check to its
payload before recording the successful constructor or consuming its source.
An explicit reference is a borrow of its element storage, not ownership of
that storage. A borrowed fixed payload may be copied only when its elements
and owned fields satisfy the fixed-storage copy contract; noncopyable owned
elements must be rejected. A match payload with transfer authority remains
eligible for ownership transfer. A `move` parameter has exactly one cleanup path. When a
`move self` method or another `move` parameter consumes one or more projected
owned fields, including several fields gathered into one struct literal, nested
literal, or enum payload result, cleanup drops only the remaining live sibling
fields and never invokes the full owner drop afterward.
Each live sibling keeps its complete cleanup, whether it is an owned enum, a
resource handle, or an aggregate. Cleanup descends field by field only through
an ordinary struct field that contains the moved path, on fall-through, early
return, and `?` propagation alike.
The semantic ownership check tracks the complete projected place. After an
owned field is moved, a later read or transfer of that field, its ancestor, or
its descendant is rejected before LLVM generation with the overlapping owned
field path. Independent sibling fields remain usable. Repeated moves within
one call follow the same place-overlap rule. Diagnostic place spelling follows
the parsed tokens, so source spacing around projection punctuation does not
change the named place.
At a branch or loop join, a moved-field state that differs between continuing
paths is a branch ownership error. The diagnostic names the affected field and
its binding; this join error takes precedence over a later overlapping-field
read derived from the same move site. All moved fields from one binding at the
same join are reported once, with duplicate names removed and names in ordinal
lexical order. Fields moved identically on every incoming path are excluded
from those affected names. If a field is moved twice inside one branch, the second move is
rejected as an overlapping field access before the branch-state comparison.

Result constructors
consume named owned payloads and transfer their single drop obligation into the
new enum value.
Inspecting a named owned enum through a match does not transfer its payload.
The original owner remains responsible for cleanup, including an early return
from an inspecting arm. A match that transfers the payload takes over its
cleanup on the arms of that match.
When a returned match consumes an outer owner on one arm, cleanup on the other
arm uses that arm's complete moved-field state and drops only live fields.
A canonical function return may select the match directly beneath its syntax
flow wrapper; ownership checks follow that selected value through result edges.
An earlier match followed by another owner use still joins its ownership state.

## Containers

Constant ranges and compile-time `each` expressions can construct collections:

```sollang
[1..10]
[1..10 -> each { it + 1 }]
{1..3 -> each { it: it * 10 }}
```

Ranges are inclusive. When their bounds and selector arithmetic are constant
integers, the compiler expands these forms into ordinary array elements or
dictionary entries before semantic analysis. An explicit item name may replace
`it`, as in `[1..3 -> each item { item * item }]`. Nonconstant expressions are
diagnosed; compile-time expansion currently has a 100,000-element limit.
Outside a collection literal, `source -> each item { ... }` is a runtime block
statement. It may be the last statement of a `Unit` function or branch; its
position does not turn it into a compile-time collection expansion.

Container storage is explicit in the type. Implementations must not silently
switch an inline owner to heap storage.

Static arrays:

```sollang
[1, 2, 3] => numbers
[0; 8] => zeros
numbers[0] => first
numbers -> len => count
```

For nominal struct elements, name the element type once and initialize each
record by field name:

```sollang
struct Point {
    x: Int
    y: Int
}

[Point; { x: 10, y: 20 }, { x: 30, y: 40 }] => points
```

This form has the exact fixed type `[Point; 2]`. Each record must initialize
every declared field exactly once. Unknown names, duplicate or missing fields,
and incompatible field types are compile-time errors. Field identity is its
name, independent of initializer order; aggregate storage follows declaration
order. Effectful initializer expressions retain source order. A numeric literal
inherits the declared integer field type only when its value fits that type;
a typed variable does not gain an implicit narrowing conversion.
An incompatible nominal field value reports the value expression's location,
the field name, and the canonical expected and actual type names. An import
alias changes the source spelling, not the declaring module's type identity.
The intrinsic `sys.file.SourceText` declaration has the builtin `SourceText`
identity before containing arrays, references, or generic applications are
interned. Qualified aliases and builtin spellings therefore share the same
element identity; a same-named declaration in another module remains distinct.
Integer-literal diagnostics use the parsed decimal value with digit separators
removed. A `CodePoint` literal outside `0..1114111` reports the range; a value
inside the Unicode surrogate interval `55296..57343` reports the surrogate
restriction separately. The same distinction applies to enum payload literals
and explicit numeric conversions of literals. Computed conversions retain
runtime range checks. A named binding remains a computed argument even when
its initializer is a literal. On Windows and the browser target, a failed computed
integer conversion reports its source function declaration identity (or `main`)
and `numeric_conversion_lower`, `numeric_conversion_upper`, or
`numeric_conversion_surrogate` before trapping. The diagnostic code does not
depend on generated LLVM block names. An integer-shaped literal in an explicit integer
conversion is checked and emitted at the destination width, even when it
exceeds the default `Int` range. A computed same-width integer conversion
checks its destination range and then preserves the original value.
A numeric literal in an explicit floating-point conversion is encoded directly
at the destination `Float32` or `Float64` precision, including decimal,
exponent, and negated literals. Converting a computed floating-point value
preserves the precision already committed to that operand before widening or
narrowing it. These rules also apply inside interpolation expressions.
An explicit numeric conversion accepts exactly one
numeric operand. A nonnumeric operand is a semantic error, including when the
conversion appears inside text interpolation; code generation does not decide
whether the operand is numeric. Its target must be a numeric type: integer
types, `CodePoint`, `Float`/`Float32`, or `Float64`/`Double`. `Bool` is not a
numeric conversion target. Converting a floating-point value to `CodePoint`
is a semantic error even when the value would be an integral Unicode scalar.
Inside interpolation, an arity error points to the conversion call; a
nonnumeric operand or floating-point `CodePoint` operand error points to that
operand. These locations use the parsed interpolation expression's coordinates.
An intrinsic flow call inside an interpolation expression contributes its
result type to the surrounding expression. For example, `Text.slice` yields
`Text`, so a numeric conversion of that result fails during semantic analysis
before LLVM emission.
An instance method flow call contributes its declared return type in the same
way. A numeric conversion of a method returning `Text` reports the nonnumeric
operand during semantic analysis before LLVM emission.
When an instance method has the same name as an intrinsic flow operation, its
declared return type governs nested interpolation expressions. For example,
a nominal `len` method returning `Int` is `Int` in arithmetic, rather than the
receiver-dependent intrinsic length type.
The same declared result type applies to ordinary instance methods inside
interpolation arithmetic, including numeric operand validation.
A floating-point conversion may appear inside an interpolation expression
when the final result has a supported display type; floating-point values
are not directly interpolatable. Binary `+`, `-`, `*`, and `/` retain their
validated floating-point operand type inside interpolation and use floating
point arithmetic at that width. `%` requires integer operands. Converting a
floating-point arithmetic result to an integer emits a numeric conversion even
when the source and target have the same bit width; the integer result selects
the interpolation writer in entry code, function arguments, and control blocks.
Nested field, indexed, and call-result member interpolation resolves each
receiver before its member or index use. The final result's type determines
display eligibility; inaccessible intermediate fields report their access
error before any display-type error. An instance method result supplies its
declared return type only after method visibility and additional argument
count are validated; a method error takes precedence over the field's display
type error. Indexing a field of an instance method result resolves the method
return, accessible field, valid index, and element type in that order. The
element type determines interpolation display eligibility. An invalid index
reports only its index error for that expression, before a potential element
display-type error.
A direct nominal struct value and a direct floating literal are not
interpolatable. Their known types determine display eligibility during semantic
analysis before Typed IR. A struct initializer error takes precedence over the
outer display-type error.
A valid unary expression inside interpolation uses its inferred result type
for display eligibility during semantic analysis. An invalid unary operand
reports its own error before any outer display-type error.
For a direct binary interpolation with known operand types, arithmetic keeps
its validated numeric type, while comparison and logical expressions produce
Bool. Operand errors take precedence over the outer display-type check.
Nested binary interpolation composes each validated child result before its
parent's type and final display check. An invalid inner operator reports its
operand error first.
Nested numeric conversions and binary expressions likewise resolve each child
before its parent, including conversions used as binary operands and binary
expressions used as conversion arguments. A failed child conversion or operand
check takes precedence over the enclosing interpolation display check.
Unary `-` and `not` around those nested expressions validate the computed child
type before producing their result and before the final display check.
A same-width integer conversion of an interpolation expression preserves its
computed operand value in each of those positions.
Names bound by stream callbacks retain their callback input type inside
interpolation, including when used as numeric conversion operands. Arithmetic
between a callback role and another numeric value applies the same matching
operand-type rule during semantic analysis, before LLVM emission. Comparisons
use that callback input type and reject mixed numeric types at the right operand.
Unary `not` checks that callback input type against `Bool` during semantic
analysis and reports a non-Boolean operand before LLVM emission.
When several interpolation fragments contain semantic errors, compilation
reports the first failing fragment in source order. A later fragment does not
add another diagnostic after that first failure.
Semantic errors inside a parsed interpolation expression report one-based line
and UTF-16 column relative to that expression. An error in `main` uses the
namespace of its unique executable source, preserved when sources are combined;
`<main>` is used when that source has no namespace. An error in a named function
uses that function's module name. The failed build writes the semantic
diagnostic to stderr without LLVM comments or worker-count notes. Compiler
diagnostic streams use UTF-8 without a byte-order mark, including on Windows.
Module names in diagnostics join parsed namespace segments with `.`; whitespace
and comments in the namespace declaration are not part of the displayed name.
For a missing field after a nominal constructor, the diagnostic points to the
member access and names only the missing field. A qualified constructor type
path, enclosing parentheses, or trivia around the member access do not become
part of the field name.
The same trivia rule applies when the member resolves to a readonly computed
member; lookup uses the identifier itself.
A plain identifier-only dotted path reports a missing member at its first
identifier. A postfix member after a call, index, `!`, or parenthesized expression
reports the parsed dot position. This is distinct from the identifier span used
for member lookup.
An enum variant after a spaced dot resolves by its identifier; a valid enum
value is then checked against the ordinary interpolation display types.
An uninvoked zero-input associated function after a spaced dot reports the
canonical `Owner.member()` call spelling in its diagnostic.
For a flow call inside `$(expression)`, semantic resolution checks a visible
instance method on the receiver before a free function of the same name.
Public methods of imported receiver types follow that same rule. An unknown
target is a semantic error at the target name's position in the interpolation
expression; LLVM generation does not choose whether the call exists.
A matching private method in an imported module reports that the qualified
function is internal to its declaring module at the same target position.
For a floating-point target, a numeric literal is first parsed as a finite
`Float64`; a `Float32` target also requires its magnitude to fit `Float32`.
An integer-shaped literal in this conversion uses that floating-point value
directly, even when its digits exceed the default `Int` range.
The diagnostic names the target spelling used in the source call.
An integer target rejects a literal with a decimal point or exponent as
`not an integer`, before integer range checking.

An array repeat with a concrete count has that exact fixed-array type. In a
declared array context its repeated value inherits the element type, so
`zeros: -> [UInt8; 32] => [0; 32]` requires neither a `UInt8(0)` constructor nor
a growable intermediate. A value-generic fixed array may be mutably borrowed;
its specialized length name is a compile-time integer in ordinary expressions
as well as in array type and repeat positions. Returning a fixed array from a
function preserves this concrete type and length across the call boundary; the
lowered pointer/length representation does not weaken `[T; N]` into `[T]`.
Copying a named fixed-array result into a returned aggregate creates independent
backing for the destination; an inline callee still drops the named source
backing at its own scope exit rather than classifying that copy as a move.
When a branch produces a copyable fixed-array value from an outer binding,
the branch result receives independent backing and the outer binding remains
available after the join. The same rule applies to copyable fixed-storage
struct results.
Each value arm of an `if`, a boolean or subject `when`, and an enum match that
yields a fixed array gives the joined result exactly one owned backing. An arm
transfers a fresh or arm-local backing and copies any other storage. A bound
result keeps that cleanup until transfer or scope exit, and a result passed
directly as a default-ownership argument is released after the call. A `?`
exit inside an arm releases the arm's live local bindings and its owned
pattern payload before the error propagates.
When an owned enum match binds a fixed-array payload, the bound payload owns
its backing independently of whether its elements need cleanup. A continuing
arm releases that backing at scope exit unless it transfers the payload.
A borrowed enum subject retains its original cleanup responsibility.
When an owned payload is matched through nested struct-field projections,
transferring that payload transfers only the projected path; owned sibling
fields remain responsible for their own cleanup and are dropped once.
Returning a copyable fixed payload from a match arm copies its backing before
the arm exits. The result owns that copy; the original payload retains its
cleanup responsibility. This is a value copy rather than an ownership transfer.
A fixed payload whose elements own storage, such as `[Bag; 2]`, has no shallow
copy. Returning that pattern binding from its arm transfers the payload backing
and every element's cleanup to the joined result; the arm does not release the
payload again. A fixed array literal whose elements are named owned locals
takes those element owners in the same way.
An owning enum constructor can instead take a named heap-backed fixed local
as its payload. The enum receives that backing and its cleanup responsibility;
the enclosing arm must not release the transferred local backing again.
Heap-backed fixed literals also retain this cleanup responsibility in entry
and nested control regions, independent of scalar element cleanup traits.
Reading a fixed-array struct field in a loop condition borrows its pointer
and length descriptor, whether the struct base is a value or a reference.
Result propagation with `?` extracts that same descriptor for fixed-array
payloads. Its success binding owns the backing until transfer or scope exit;
copying the binding into a struct initializer preserves its original cleanup.
Direct named assignment to an existing owned fixed-array field instead
transfers the backing, releases the previous field value, and clears the
pattern binding's runtime ownership flag only on the path that stores it.
An arm that does not perform that assignment still releases its payload.
An owning enum constructor can also transfer an owned fixed pattern payload;
its completed store clears that pattern's cleanup flag. A payload borrowed
from a reference subject or readonly fixed input instead receives independent
backing in the new enum, and the original owner retains its cleanup.

Dynamic arrays:

```sollang
[10, 20; ~] => values!
values! -> push(30)
values![2] => third
values! -> capacity => capacity

99 => values![1]
```

`capacity` accepts growable arrays, bounded arrays, dictionaries, and `Arena`.
The same receiver contract applies inside interpolation, including readonly
owners and projected fields. Fixed arrays, slices, and `Text` have no capacity
operation and are rejected before LLVM emission. Interpolated calls preserve
source order and evaluate each expression once.
Collection `len` returns `Int` for arrays, slices, dictionaries, and `BitSet`.
`Text`, `SourceText`, `Arguments`, and mapped-byte `len` return `UIntSize`.
These result types are preserved through flow targets and branch fields.
`len` and `capacity` take no arguments. Their argument-count diagnostic is
reported at the flow target before receiver eligibility or user-method lookup,
including when the receiver does not support the intrinsic. With no arguments,
an unsupported receiver continues through ordinary method and function lookup.
Collection `capacity` has an `Int` result; `Arena` and mapped-byte capacities
have a `UIntSize` result. Interpolation preserves that result width for both
printing and expressions that compare it with an ordinary bound value. An
`Int` capacity query checks that the backing capacity is at most `2147483647`
before narrowing; a larger capacity traps instead of wrapping to zero or a
negative result. This check does not restrict valid source capacity hints.

Bounded inline arrays and dictionaries:

```sollang
[Int; <=8] => recent!
recent! -> push(10)
recent! -> capacity => eight

{Int: Int; <=8} => scores!
scores! -> put(7, 70)
```

`[T; <=N]` and `{K: V; <=N}` store their initialized length and all storage
inside the owner value. `N` is a positive integer and part of type identity.
They never allocate, reallocate, free, or spill. An initializer larger than
`N` is rejected before semantic lowering. Runtime insertion past `N` traps
before mutation. Moving or returning the value copies its complete LLVM value
representation, so no pointer may outlive a callee stack frame.

A storage suffix belongs only to the collection whose outer delimiters contain
it. In `{Int: [Int; <=4]}`, the dictionary is growable and its array value has
capacity 4. In `{Int: [Int; <=4]; <=8}`, the dictionary capacity is 8 and the
array-value capacity remains 4. An `Option<T>` wrapper preserves these storage
identities; nested type arguments do not supply their parent's capacity.

Extended collection constructors keep their representation visible:

```sollang
Set<Int>(16) => seen!
Deque<Int>(16) => queue!
BinaryHeap<Int>(16) => priorities!
BitSet<128>() => flags!
```

The first three are nominal heap owners with an explicit initial capacity.
`BinaryHeap<T> -> peek` reads the largest element without mutation and accepts
an immutable owner or readonly reference. `pop` removes that element and
requires mutable storage. Both operations trap when the heap is empty.
On Windows and the browser target, the diagnostic uses the source function
identity and the stable code `binary_heap_empty`; generated basic-block names
do not identify this source-level failure.
Heap-backed dictionary and Set storage allocation traps on failure before
initializing controls or accessing entries. This also applies to insertion
growth and same-capacity rebuilding; allocation failure is not an empty or
missing-key result.
`Set<T>(N)` requires a positive `Int` literal. Its bucket capacity is the next
power of two at least `max(ceil(8 * N / 7), 16)`. Normalize the request and
round the bucket count in 64-bit arithmetic, before any multiplication;
`N = 2147483647` therefore produces `4294967296` buckets. This does not narrow
the valid source hint range. Querying a capacity that exceeds `Int.MaxValue`
uses the ordinary checked `capacity` conversion and traps.
`BitSet<N>` is a nominal fixed inline owner. Set storage contains no dummy
value, deque indexing uses a power-of-two ring, heap mutation preserves the
heap invariant, and bit-set words use fixed-width `UInt64` storage.
For an admitted positive Int32 bit count `N`, the word count is
`(Int64(N) + 63) / 64` and the inline byte size is eight times that count.
Type layout, emitted storage types and ordinary or interpolated intrinsics
use the same word count. In particular, `BitSet<2147483647>` has 33554432
words and a 268435456-byte inline layout; rounding must not wrap in Int32.
`BitSet<N> -> count` accepts no arguments and returns `Int` by counting set
bits across every inline word. Unused bits in the final word do not contribute
to the count. It has the same result and diagnostic behavior
inside text interpolation; other receiver types may resolve a user `count`
method through ordinary value-flow lookup.
`BitSet<N> -> contains(index)` takes exactly one `Int` bit index and returns
`Bool`. The index is checked against `0 <= index < N` at runtime; an invalid
index traps. These type, arity, result, and bounds rules also apply inside
text interpolation, including a readonly `ref BitSet<N>` receiver.

Concrete `Set<T>`, `Deque<T>`, `BinaryHeap<T>`, and `BitSet<N>` owners are valid
`mut` function inputs. Set, Deque, and BinaryHeap preserve their dictionary or
growable-array storage contract. BitSet passes the address of its fixed inline
words, so mutations update the caller storage without an allocation or copy.
The same address contract applies to additional inputs, forwarding, and
mutable BitSet fields.

A readonly `ref Set<T>` input may be iterated directly with `each`. Iteration
reads the referenced dictionary descriptor before extracting storage and bucket
capacity, then visits occupied keys. It borrows the descriptor and any owned
key payloads; it neither transfers ownership nor destroys the caller's keys.
An empty set produces no iterations.

`Set<T>.insert(value)` and `Set<T>.remove(value)` return `Bool` to report whether
membership changed. Their result can continue to another value-flow target;
mutation still requires writable owner storage and the canonical element type.
`contains(value)` is readonly, takes exactly one value of
the canonical element type `T`, and returns `Bool`. The same argument and result
rules apply inside text interpolation, which uses the Set's ordinary hash and
equality lookup. An invalid argument is diagnosed before a surrounding `?`.
Set insertion transfers owned storage from its argument, including when an equal
key already exists and the incoming key is dropped. A transferred named owner
is unavailable to subsequent source expressions. `contains` and `remove` borrow
the query value; removal drops only the stored key.
A set entry occupies exactly
the aligned key stride. Removal writes a tombstone so later probe-chain members
remain reachable. At the exact one-eighth-live transition, the bootstrap
implementation performs one same-capacity rehash to bound accumulated
tombstones. `Deque<T>` exposes readonly `front`/`back` and mutable
`pushFront`, `pushBack`, `popFront`, and `popBack`. It deliberately exposes no
indexing or ordinary array `take`, because those operations would leak its
physical ring representation. Empty `front`, `back`, or pop traps before a load.
A `Deque<T>(N)` constructor requires a positive `Int` literal and rounds its
capacity to the least power of two greater than or equal to `N`, starting at
one. Growth preserves logical order and transfers owned elements to the new
backing storage before releasing the old storage.

[10, 20; ~] => values
values -> append(30) => values
values -> updated(0, 99) => values
```

Dictionaries:

```sollang
{ 1: 100, 2: 200 } => scores!
scores! -> put(3, 300)
scores! -> putIfAbsent(3, 999) => inserted
scores![3] => score
scores! -> len => count

{ 1: 100, 2: 200 } => frozenScores
frozenScores -> updated(2, 250) => frozenScores
```

Container rules:

- A bare empty fixed-array literal `[]` defaults to `[Int; 0]` when no
  contextual element type is supplied. A contextual element type takes
  precedence over that default; typed-empty storage forms retain their
  explicit element type and storage shape.
- A concrete fixed-array type length is a decimal integer in `0..2147483647`;
  a bounded-array type capacity is a decimal integer in `1..2147483647`.
  Fractional and out-of-range tokens are syntax errors at the numeric token.
  The parser checks that token before expecting the closing bracket or body,
  so a later syntax error does not replace the invalid extent diagnostic.
  CLI and language-server messages use the same fixed-length or bounded-capacity
  reason. Compile-time value parameters in fixed-array types retain their
  separate generic contract.
- Numeric digit separators are removed before checking array extents, capacity
  hints, and repeat counts; `4_096` has the same value as `4096`.
  A typed empty-array capacity hint and a numeric repeat count must be in
  `0..2147483647`, including zero. A capacity hint reserves backing without
  adding elements: `[T; N~]` starts with length zero and capacity `N`.
  Lowering preserves that entire capacity range. Backing byte counts are
  calculated in 64-bit arithmetic before allocation; a valid capacity must not
  wrap its byte count or become a logical repeat length.
  A repeat count creates elements. The capacity hint is checked before its
  trailing `~` and closing bracket. A repeat count is checked after the closing
  bracket, so a missing `]` takes priority over an invalid repeat count.
- After a comma-separated list of array elements, `;` introduces either
  `~` or `<=` followed by a capacity. A bare count is only a repetition
  after a single element. For example, `[1, 2; 4]` reports an expected
  `~` at `4`, while `[1, 2; <=4]` has bounded storage.
  Leading `[` expressions use array-literal parsing; an abandoned speculative
  enum-constructor type annotation cannot replace their diagnostics.
- A bounded dictionary type capacity and a `BitSet<N>` size are positive decimal
  integers in `1..2147483647`, with digit separators allowed. Zero, fractions,
  and overflow are rejected at the numeric token before the closing `}` or `>`.
  CLI and language-server diagnostics share the same respective reason.
- Dictionary literals check numeric capacities before the closing brace. A typed
  empty dictionary capacity hint is a nonnegative decimal `Int32`; a bounded
  capacity is positive. A populated dictionary's bounded capacity must also be
  at least its parsed initializer count. Nested dictionary entries belong to
  their own literal and do not increase the enclosing initializer count. Digit
  separators do not affect the value. CLI and language-server diagnostics retain
  the numeric token's location and the same owning capacity reason.
- A dictionary literal uses its own final storage suffix. A typed initializer
  separator and nested storage suffixes do not determine the enclosing capacity.
  Inferred key and value types are resolved recursively; a nested dictionary
  retains its dictionary type and capacity as the enclosing value type. Explicit
  key/value annotations and contextual nominal record types remain authoritative.
- A contextual nominal record checks construction visibility before field names
  and duplicate labels. It then checks required fields in declaration order,
  inferring each present value before checking a later missing field; extra
  fields are rejected afterward without inferring their values. Labels identify
  fields and never read same-named local bindings. Bare numeric literals inherit
  the declared field type with target-sized range checking. Integer arithmetic
  carries that field context recursively to bare operands; each operand subtree
  is inferred before its parent checks both operand types. Floating values retain
  their type in an integer field. An already typed value retains its type.
  Integer-valued `if` and `when` fields pass context to continuing arms' terminal
  numeric literals and nested selections. Conditions, subjects, and earlier
  block statements keep independent types. Array literal fields retain their
  declared storage shape and give elements the declared element type. Element
  inference and its diagnostics precede fixed-length and bounded-capacity checks.
  Repeated array fields apply the same element and storage context; their logical
  length is the source repeat count, independent of inline capacity or the single
  repeated value node. These rules also apply to dictionary index keys,
  index assignment, `put`, and `putIfAbsent`, including mutable parameters.
  Report the selected field inference or construction error once, before later
  generic initializer diagnostics.
- A typed empty dictionary header ends at its closing brace (allowing intervening
  newlines). A comma after a `Name: Name` pair keeps it on the entry-literal path;
  a typed empty header cannot consume a prefix of a populated record.
- Static arrays are owned fixed-size `[T; N]` values stored inline in the owner.
- Dynamic arrays own `ptr`, `len`, and `capacity` metadata plus their payload
  storage. The normal payload placement is heap storage.
- A nonempty dynamic-array literal bound to an immutable local may instead use
  inline stack payload storage when the compiler proves every remaining use is
  readonly and the owner does not escape. This optimization does not change the
  source type or syntax.
- Dictionaries infer homogeneous key/value types and own Swiss-style control
  bytes plus type-aligned key-value entries. `Int` and `Text` currently provide
  the required built-in hash/equality operations; local/imported nominal keys
  use explicit static `Hash`/`Eq` implementations. Values may be scalar, `Text`,
  or inline/owned user values; owned entries receive recursive destruction.
  `{Key: Value; N~}` creates an empty typed dictionary with a capacity hint.
  A populated growable literal starts with a bucket capacity equal to the
  next power of two at least `max(2 * entryCount, 4)`. An explicit empty
  capacity hint uses the same rule with `N` in place of `entryCount`, including
  `N = 0`; an empty dictionary without a hint retains zero capacity and null
  storage. Only a suffix after the complete value type supplies a hint.
  For example, `{Int: [Int; 2]}` starts with zero buckets and
  `{Int: [Int; 2]; 1_7~}` starts with 64. Capacity normalization and
  backing byte arithmetic use 64-bit values. The valid `Int32` hint
  `2147483647` normalizes to `4294967296`
  buckets, without wrapping or narrowing the source hint range. Initial
  entries use the dictionary's hash and probing rules to
  choose buckets, so spare capacity does not change lookup or insertion.
  Repeated equal keys in a populated literal replace the resident value;
  the last value wins and `len` counts distinct keys. Replacement keeps the
  resident key, destroys an incoming owned equal key and the previous owned
  value exactly once, and transfers the new value into that slot. New keys
  increment the length. These rules apply to growable and bounded literals
  in entry, function and nested control-flow expressions. A bounded literal
  still admits capacity by the parsed initializer count, before deduplication;
  repeated keys cannot bypass that syntax check. Literal preallocation uses
  the initializer count as an upper bound and needs no table growth.
  `{Key: Value; keyExpression: valueExpression, ...}` gives nonempty entries
  an explicit type context. Key and value annotations accept imported qualified
  paths and the same recursive type syntax as function signatures.
  Controls have a 16-byte mirrored tail followed by an aligned entry region.
  An `Int` key/value entry contains two 32-bit fields with an 8-byte stride;
  heap and inline payload sizing use that same entry layout.
  Lookup compares one LLVM `<16 x i8>` group at a time, extracts H2 and empty
  masks, checks only matching-key candidates, and advances by 16 buckets.
  Mirroring makes a group crossing the final bucket contiguous without a wrap
  branch. Primary and mirrored control bytes are updated together.
  Indexed reads check all matching-key candidates in a control group before
  an empty control byte ends the search, including after tombstone reuse.
  A bounded dictionary `{K: V; <=N}` has a fixed entry limit `N` and owns
  its table storage inline as a value: the value contains its length and
  aligned control/entry bytes, not a pointer to a heap table. Its bucket
  count is a separate power-of-two probing capacity with at most 7/8 load.
  Calls and returns carry the whole bounded value; a receiver derives table
  addresses from its current owner after the transfer, not from a pointer
  retained by the callee. Dropping a bounded owner destroys occupied owned
  keys and values once but never frees the inline table. A readonly bounded
  parameter does not acquire ownership of, or free, the caller's storage.
  Bounded arrays and dictionaries contribute owned-storage responsibility only
  through their element, key, or value types. A nominal record containing only
  scalar bounded storage remains copyable. Fixed and growable array backing
  retains its storage responsibility even when the elements are scalar. Semantic
  indexed-read eligibility and subsequent ownership checks use the same rule.
  Dictionary intrinsics `put(key, value)` and `putIfAbsent(key, value)` require
  exactly two arguments whose resolved types match the dictionary's declared
  key and value types. A mismatched type or argument count is a semantic error
  before LLVM emission; a user-defined method with the same name is not a
  dictionary intrinsic.
  `putIfAbsent(key, value)` performs the grouped lookup once and inserts only
  on a vacant entry. It returns whether insertion occurred. For owned
  arguments, the call is a transfer on both paths: a duplicate keeps the
  resident key/value and destroys the incoming equal key and unused value
  exactly once. No entry pointer escapes across a possible rehash.
  Heap arrays, heaps, deques, dictionaries, and sets accept
  `owner! -> reserve(nonnegativeCount)`. The intrinsic must end the value
  flow and takes one `Int` argument. Like dictionary `put` and `putIfAbsent`,
  it requires a named mutable container binding. A field of a mutable owner
  does not satisfy this requirement. Arrays and heaps reserve exact element
  slots; deques round upward to a power of two; dictionaries and sets compute
  enough power-of-two buckets to keep the requested entry count at or below
  7/8 load. A request no larger than current capacity is a no-op. Bounded
  inline collections reject `reserve` because their capacity is part of their
  type and cannot change.
  Growing an ordinary heap array with `reserve` traps on allocation failure
  before copying old elements, releasing their backing, or committing a new
  pointer and capacity.
  Ordinary heap arrays accept `owner! -> pushAll(fixedArray)` when the element
  type is copyable and exactly matches. The source expression is evaluated once;
  lowering checks addition overflow, reserves the combined length at most once,
  copies its contiguous fixed storage, and updates logical length after the copy.
  Dynamic-array sources are excluded to prevent source/receiver alias
  invalidation. `BinaryHeap`, `Deque`, bounded arrays, and owned elements do not
  expose this operation; invariant-preserving or move-explicit bulk APIs are
  separate language surfaces.
  The legacy `{Int: Int}` layout also supports readonly stack promotion; other
  specializations currently use heap payload storage.
- Typed empty arrays and dictionaries without capacity hints begin with a null
  pointer and zero capacity. Their first mutation allocates initial storage;
  readonly use of the empty value performs no heap allocation.
  A qualified element type in a typed empty array follows ordinary full-name
  type resolution and visibility rules. A missing or inaccessible qualified
  type is diagnosed at the array literal; a same-named local or builtin type
  cannot replace it. Diagnostic names retain every path segment after import
  alias expansion, including a missing member beneath a known namespace.
  These lookup errors are rejected before LLVM emission.
- `[T; N~]` is a typed empty growable array with `len == 0` and
  `capacity == N`; its payload allocation is performed once at construction.
- Indexing is checked. Out-of-bounds array access and missing dictionary keys
  trap in the current runtime slice.
- A mutable growable-array owner exposes the canonical atomic operation
  `values! -> exchange(left, right)`, where both indices are `Int`. The
  receiver, left index, and right index are evaluated exactly once in that
  order. Both bounds are validated before either element is loaded or stored;
  an out-of-bounds index traps without beginning the exchange. Equal valid
  indices are a no-op. Distinct valid indices exchange the complete element
  representations without copying, allocating, dropping, changing length or
  capacity, or exposing a partially initialized place. The operation returns
  `Unit`, must be the final flow target, and is not available on fixed arrays,
  bounded arrays, `BinaryHeap`, or `Deque`.
- Dictionary `owner! -> take(key)` traps for a missing key and transfers the
  removed value to its result binding without dropping that value. It drops an
  owning removed key. A growable dictionary allocates replacement storage at
  the same capacity, rehashes the remaining entries, and releases its old
  storage once. A bounded inline dictionary marks the removed slot as a
  tombstone in place and does not allocate replacement backing.
  Both storage forms produce the declared value type as the semantic result
  of `take`; subsequent projections use that value type.
- An indexed element that recursively owns storage is a place, not a copied
  value. Field and nested-index projections preserve that place identity, so
  `symbols![key].payload -> inspect` and `symbols![key].payload![0] -> inspect`
  may be passed directly to a default readonly function input. That borrow
  lasts only for the call expression. Binding, returning, storing, or mutating
  through the indexed result or one of its projections is rejected. Use
  `owner! -> take(indexOrKey) => value!` to transfer ownership out explicitly.
  A `take` cannot invalidate a place with a borrowed `Text` view or a readonly
  reference that has a reachable later use. For arrays, the selected element
  includes the receiver's field projections. Distinct constant indices are
  disjoint, and a dynamic index may overlap any element. Dictionary `take`
  checks for live loans across the receiver's entries because removal can
  relocate the remaining entries.
  Passing an owned indexed result to a mutable input reports the rejected
  index read at its bracket before checking the root binding's mutability.
  A readonly call through one or more field/index projections rooted in a named
  owner never schedules the indexed element for independent cleanup; the root
  owner remains live and performs the one final recursive drop. When the same
  projection is rooted in a fresh anonymous factory result, the complete
  factory owner instead remains alive through the call and is dropped exactly
  once afterward. Scalar sibling projections do not change either rule.
- A `move` input consumes the complete named owner, including an instance
  receiver declared `move self`. A later reachable read of that name is an
  unknown binding unless a new owner has been bound or the mutable place has
  been reinitialized. This applies to user structs as well as built-in affine
  values; the moved argument's position in a call does not change the rule.
  Every declared `move` parameter, including additional call arguments, takes
  a named owner, a direct field of a `move` input in the current function, or
  a fresh owner-producing expression. A nested field path, indexed place, or
  field of a local owner must be extracted into a named owner before passing it.
  Direct and flowed calls enforce this rule during semantic analysis, before
  LLVM generation.
  Collection insertion transfers the completed argument value. Reading an
  owner to compute a scalar argument does not transfer that owner. Reachability
  follows completed control flow: when every continuation after a move returns
  from the function, a later read on a non-moving path remains valid. A branch
  that can continue with the owner moved instead fails at the ownership join.
  This join uses the resolved callee and every declared `move` parameter for
  direct calls as well as flowed calls. In `receiver.method(arguments)`, the
  receiver is the primary input and the explicit arguments are the additional
  inputs; an argument cannot be mistaken for the receiver. Semantic argument
  bindings use that same receiver-first order for direct and flowed instance
  calls, including receivers supplied as function parameters. A namespace- or
  type-qualified function path does not introduce an implicit runtime receiver.
  Reading a named readonly receiver materializes one reference layer for
  dispatch and value compatibility. Its declared borrowed origin still governs
  move rejection and mutable-owner checks.
  A call that consumes a `move` input must be a direct expression or a direct
  flow target fed by a named owner. Do not nest that call inside another call's
  argument, a flow source or another expression; bind its result first, then
  use the binding. A statement-level call that itself consumes a `move` input
  may receive such calls as arguments. Member access, `box`, struct and product
  literals, and enum-match expressions end the enclosing search for nested
  calls. Statements inside those expressions still validate their own binding
  values, explicit returns and expression statements. The search through an
  `if` or `when` used as a call argument includes its block statements and final
  values, in both Unit- and value-returning functions. A function's implicit
  final value is checked by this restriction only when its body is Unit-typed;
  its preceding statements are checked regardless of the result type. The
  compiler reports this restriction during semantic analysis, before LLVM generation.
  If a move argument fails the named-owner check, report that argument's
  error without an additional nested-call error on the enclosing expression.
  A `when` or enum-match subject is evaluated before its arms. A move in that
  subject remains a move on every continuing arm; returning arms contribute no
  ownership state to the continuation. Mixed ownership is diagnosed during
  semantic analysis at the containing control expression.
  A struct, product, enum or array literal that captures a whole named owner,
  including an untyped array literal such as `[owned]`, consumes that owner
  like a `move` input. An `if` or `when` must consume an owner declared before
  it on every continuing branch or on none of them, and this rule also applies
  through nested `if` and `when` expressions and inside enum-match arms. The
  diagnostic names the outermost mixed `if` around the consuming path, or the
  innermost mixed `when` when that path has no mixed `if`. An enum match itself
  may consume an outer owner on only some arms; the owner is released exactly
  once, by the consuming arm's transfer or by cleanup on the other arms.
- Storing a value in an array element, struct field, or collection consumes the
  source binding only when its canonical type recursively owns storage or a
  unique resource. An imported struct containing only copyable fields remains
  copyable after storage, just like a local struct with the same fields. The
  expression's origin or the module in which the struct was declared is not
  evidence of ownership transfer.
- Extracting a stored field whose type reaches heap-backed storage partially
  deinitializes that exact move path. Sibling fields remain usable, while the
  whole owner, the same path, and descendants of that path are unavailable
  until the field is reinitialized. A scalar-only nominal field is a copyable
  value and does not partially move its parent. If the moving control-flow path
  returns before a later use, that use is reachable only from a non-moving path
  and remains valid. The checked self-host compiler reports reachable explicit
  extraction/call/assignment violations as E17 before printing an LLVM target
  header. Implicit owned projections nested inside readonly request literals
  retain drop-tracking metadata but are not classified as explicit E17 moves.
  A local affine aggregate or a `move` input may transfer one of these exact
  paths directly; a readonly receiver, readonly parameter, or captured outer
  owner may not. Extracting an owned path through a mutable binding or mutable
  borrow is valid only when the immediately following statement infallibly
  reinitializes that same path. No call, branch, fallible expression, or access
  to another path may intervene, because the mutable owner must never be
  observable or returned in a partially initialized state.
  An owned match payload may transfer an exact field path into a returned
  aggregate. Ordinary arm completion and explicit early return both destroy
  only its remaining live siblings, exactly once; the payload view does not
  create a second owner or cleanup obligation.
  In the current slice, field assignment accepts only a direct field target.
  Therefore an owned nested field cannot be extracted through a mutable
  binding or mutable borrow: there is no supported nested assignment with
  which to restore that path. Transfer the containing owner through a `move`
  input, or borrow the nested field for a readonly call. This restriction does
  not prevent an affine local or a `move` input from transferring a nested
  owned field while retaining independent sibling fields.
- A function may return `Text` produced by `slice` from one or more
  default-borrowed `sys.file.SourceText` inputs. The compiler infers the union
  of every possible input origin; no lifetime parameter is written in the
  common case. Return-origin inference for readonly references and borrowed
  `Text` reaches a fixed point across callees before caller mutation or escape
  checks; declaration order cannot freeze a partially known origin union.
  In a multi-stage flow, a returned reference maps to the actual value entering
  the final stage, including the origins selected or replaced by earlier calls.
  Parenthesizing an intermediate flow does not change its return origins.
  The same origin union is inferred recursively when borrowed
  `Text` values are stored in a returned struct, fixed, growable, or bounded
  array, readonly array view, or dictionary, including explicit early-return
  paths. Containment follows nested nominal fields independently of declaration
  order and both key and value types of growable or bounded dictionaries.
  Passing such an aggregate through a `Text`-containing function parameter
  transfers its existing origin union without treating an aggregate made only
  from static or owned `Text` as
  borrowed. Field and index projections inherit the aggregate's origins.
  An owned carrier of `Text` spans owns its descriptors, not the referenced
  UTF-8 bytes. Returning an externally backed `Text` payload may outlive a
  moved carrier's descriptor storage; the caller retains the payload's upstream
  loans. This does not permit a view of a consumed byte buffer, `SourceText`,
  mapped storage or `Arena` to escape. Return checking resolves the selected
  field/index place rather than treating every owned sibling as the byte owner.
  Moving, replacing, or mutating any origin while a derived value is live is a
  compile-time error. A call checks the exact consumed argument place for each
  `move` parameter, including additional parameters; moving an unrelated
  argument does not invalidate a readonly receiver's borrowed origin.
  Reassigning an outer mutable `Text` binding inside a continuing loop updates
  that binding's storage. Its possible incoming and loop-assigned origins are
  retained at the loop join until their last reachable use. Separate lexical
  bindings do not share loans merely because their names have equal spelling.
  CFG last-use analysis ends the borrow after the final
  reachable aggregate or projection use, so the origin may be moved later.
  Reading an independent non-Text field of an ordinary struct does not keep a
  sibling borrowed Text field live; this also applies inside interpolation.
  References inside string interpolation are uses of the borrowed view. A
  reachable future interpolation or loop backedge keeps its origin live; an
  interpolation confined to an exclusive branch does not extend that loan
  into the other branch.
  Origin metadata is compile-time-only and does not alter struct or container
  ABI. Borrow conflicts are compared by canonical place path. The whole owner
  overlaps every projection, equal paths overlap, and a path overlaps each of
  its descendants. Different stored struct fields and unequal compile-time
  numeric array indices are disjoint at their first difference. A runtime
  index, or projections whose disjointness cannot otherwise be proven, remain
  conservatively overlapping.

Borrow-origin flow state distinguishes an unknown place from a value that is
known to have no borrowed storage origin. Bindings and flow bindings whose
`Text`-carrying value is owned or backed only by static storage retain an
explicit empty-origin state. Mutable rebinds and control-flow joins propagate
that state together with nonempty origin sets. Consequently, aliasing and
returning a mutable value selected only from static string literals is valid,
while any reachable rebind from local `SourceText` storage keeps its concrete
owner origin and is rejected if it escapes the function.
A complete ownership transfer ends the consumed binding. A later binding with
the same name creates a fresh owner rather than replacing live owned storage.
Moving only a field does not end its containing owner, and a transfer on only
one continuing control-flow path does not establish a consumed owner at the join.
A binding's borrowed-view or readonly-reference loan cannot invalidate a move
or mutation evaluated before that binding in source order. Lowered binding-shell
ordinals alone do not establish that the loan is already active. Existing loop
and reaching-version rules continue to govern loans carried from prior iterations.
An owned `SourceText` has no upstream borrowed origin, but a `Text` slice
returned from a call that reads it borrows the `SourceText` owner place. An
empty carrier entry for that owner cannot erase the origin of the new slice.
This rule also applies through a readonly `ref SourceText` input, an owned
`SourceText` field, or an array element. Classify a reference input by its
materialized value type before mapping the returned view to the caller's
owner. An owned `SourceText` field has its own storage lifetime; an unrelated
borrowed `Text` sibling does not supply that lifetime. A `Text` field that
already borrows external bytes retains those external origins.

- A user struct field may have type `ref T`. The reference remains a plain
  pointer in the runtime layout, while the compiler attaches its inferred
  origin to the containing value. Indexing an array-valued reference field
  reads the referenced array without transferring ownership of its storage.
  A function may return such a struct only
  when every possible stored reference originates from a reference-bearing
  input; returning a reference to callee-owned storage is E22. Aliasing a
  reference-bearing struct or receiving it from a function preserves its
  reference origins, including nested and structural-product field paths.
  Moving, rebinding, or mutating an overlapping owner while a stored reference has a
  reachable later use is E23. Liveness is field-sensitive: using a scalar
  sibling after the stored reference's final use does not keep the reference
  live. Each stored reference field retains its own origin and reachable last
  use; using a different reference field does not extend that field's loan.
  E23 identifies the same complete field path used by the lifetime check.
  No lifetime or origin parameters appear in source syntax. Reference
  fields in enum payloads and array/dictionary element storage remain outside
  this implemented struct vertical.
- Indexed assignment validates the element value before the index, before LLVM
  generation. Array indexes have type `Int`; dictionary indexes have the exact
  declared key type; `MutableMappedBytes` indexes have type `UIntSize` and values
  have type `UInt8`. Already typed numeric values require explicit conversion
  when their type differs from the destination element or index type.
  A named readonly reference used as the value or index reads one reference
  layer before this type check, as in other ordinary name reads. This does not
  convert a different nominal or numeric type to the destination type.
- `push`, `put`, and indexed assignment require a named mutable owner binding
  created with `=> name!`.
- `array -> each item { ... }` binds `item` to the concrete element type for
  fixed and dynamic arrays. Owned elements are readonly borrows for one block
  invocation and are never dropped separately from their array owner.
- `dictionary -> eachKey key { ... }` and `dictionary -> eachValue value {
  ... }` scan occupied Swiss-table slots and bind the concrete K or V type.
  Iteration order is unspecified. Owned items are readonly per-slot borrows.
- `Int` and `Text` have built-in dictionary hash/equality. A local or imported
  nominal key, including one that recursively owns storage, must implement
  `Hash.hash: self -> Int` and `Eq.eq: self -> Int`.
  `Eq.eq` returns the canonical equality-class integer, and equal keys must
  return the same hash. Dispatch is statically specialized with no vtable.
- When dictionary K is a struct, `dictionary[{ field: value, ... }]` is a
  contextual K literal equivalent to `dictionary[K { field: value, ... }]`.
  All fields remain required and type checked; elsewhere braces retain their
  dictionary-literal meaning. The same contextual key rule applies inside a
  text interpolation. Its field labels are names and its values follow the
  declared field types; `true` and `false` in value position are Bool literals.
- A dictionary literal whose declared V is a struct likewise interprets a
  nested `{ field: value, ... }` entry value as a contextual V literal. Field
  names must be identifiers, every declared field is required exactly once,
  values retain their declared types and ownership, and source field order does
  not change the struct layout.
- `append` and `updated` consume a named source owner and return the moved owner.
  After the transform, the source binding is no longer live. The target may
  reuse the same name because the old owner is consumed before the new owner is
  bound.
- `append` reuses the existing dynamic-array buffer when capacity remains and
  grows/free-replaces only when capacity is full. Dynamic-array `updated` writes
  into the moved buffer after a bounds check. Dictionary `updated` reuses the
  `put` path, which performs expected O(1) hash-table lookup/update/insert and
  grows/rehashes at the load threshold.
- Move-consuming owner-returning operations must be final flow targets and must
  be bound directly with `=>`, so the compiler has a drop point for the moved
  heap owner.
  When a preceding function in the same flow returns an owned container, the
  final operation consumes that returned owner. It does not read the original
  binding again after a `move` call has consumed it.
- Heap-owning container creation must happen directly at a binding site or as
  a fresh block/function result transferred to a caller binding, so the compiler
  can insert deterministic cleanup. A generic constructor such as `Set<T>(N)`
  or `Deque<T>(N)` is a fresh creation expression at that result boundary.
- Heap-owning containers may be created inside nested blocks. The compiler drops
  block-local owners at the end of that block unless the final block expression
  moves the owner out as the block result.
- A block result may move a block-local growable array or dictionary owner out
  to the surrounding binding. Moving an outer owner out through an inner block
  result is rejected, except when every return branch transfers the current
  function's own `move` input to the function result.
- An `if`, `when` or enum-match result that owns storage, such as a growable
  array or a struct with owned fields, may be passed directly as a
  default-ownership argument or be the receiver of `len`. The call borrows the
  joined result, which is released once after the call returns. Passing it
  directly to a `move` parameter is rejected; bind it first.
- A field projection whose type owns storage, such as `holder.values`, cannot
  be the result of a block, `if`/`when`/match arm, function body or `return`:
  the projected storage still belongs to its root owner. Return the root owner
  or create a fresh value in that block instead. Copyable fixed-storage
  projections are copied. When the root is a binding borrowed from outside the
  block, the borrowed-owner diagnostic is reported instead.
- User functions may return concrete `[T; ~]` and `{K: V}` owners. The returned
  owner must be bound directly by the caller so the caller owns the drop point.
  Calling such a function as an anonymous flow source is rejected.
- User functions may accept generic `[T]` readonly views. A static, fixed, or
  growable `T` array can be passed to `[T]` without transferring ownership.
  The callee can read with indexing, `len`, and `each`, and can use `fold` on
  an `[Int]` view, but cannot
  mutate or store the view beyond the call. A field or index projection rooted
  in a named owner may be borrowed directly for that call; it does not need a
  temporary owned binding and the root owner remains live.
- A readonly `[T]` view uses the `{ ptr, i64 }` data/length descriptor: 16
  bytes with 8-byte alignment. A `ref [T]` argument addresses that descriptor,
  independent of the element type. Taking this reference does not transfer
  ownership or extend the view beyond its permitted call lifetime.
- User functions may accept any supported concrete `{K: V}` as a readonly
  dictionary view. The
  callee receives `ptr`, `len`, and `capacity` metadata by value and may use
  indexing, `len`, and `capacity`. `put`, indexed assignment, `updated`, return,
  and storage beyond the call are rejected. The caller remains the owner.
- User functions may accept mutable struct and container borrows such as
  `mut State`, `mut [T; ~]`, and `mut {K: V}`. The caller passes either a named
  mutable owner such as `state!`/`values!` or a field or index place rooted in
  that owner, such as `state!.transcript`. Projected mutable borrows address the
  original field storage rather than a copied aggregate. The callee can use
  existing mutable operations such as `push`, `put`, and indexed assignment,
  and the caller keeps ownership after the call.
  An inlined block function preserves this address across calls to its
  callback. An indexed exchange through its mutable parameter updates
  the caller's array in place, including when elements own storage.
  A growable array passed to a mutable parameter must have disjoint
  storage from other growable array or slice arguments to that call. This
  includes a flowed primary argument. The diagnostic points at the later
  conflicting argument. Readonly arguments may share storage. Distinct
  fields of the same owner are disjoint.
  Declaration admission uses the outer storage shape for both the primary and
  additional inputs of a generic function. A generic element type does not
  make a slice or enum mutable storage: `mut [T]` and `mut Option<T>` are
  rejected even when the function is unused. A bare `mut T` defers this check
  until specialization; `mut [T; ~]`, `mut [T; N]`, and mutable dictionaries
  retain their declared container shape.
- User functions may accept `move [T; ~]` and `move {K: V}` owners.
  Passing such a value moves ownership into the callee. The caller binding is
  no longer live after the call. The callee drops the parameter at function
  exit or returns it directly or after move-consuming transforms. A returned
  owner must be bound directly by the caller, which receives the drop duty.
  Conditional returns must transfer the input on every branch or on none.
- Native Windows and Linux targets emit platform allocation/free primitives and
  drop dynamic arrays and dictionaries at scope exit.
- Browser WebAssembly rejects heap-placed containers until the target has a
  linear-memory allocator. Stack-promoted readonly dynamic arrays and
  dictionaries require no allocator and are accepted.
- Fixed-array generic contracts, type-preserving collection iterators, and
  user-defined local/imported dictionary `Hash`/`Eq` key dispatch are
  implemented. Compile-time `Int` value parameters specialize fixed repeat
  counts and `[T; N]` input contracts; a fixed array must match the specialized
  compile-time length.

## Lexical Design

The lexer must be single-pass and allocation-conscious.

Initial token categories:

- keywords represented by identifier text in the current lexer: `main`, `each`,
  `in`
- identifiers
- string literals, including interpolation markers inside string mode
- decimal integer literals
- punctuation: `{`, `}`, `[`, `]`, `(`, `)`, `..`, `~`, `.`, `,`, `;`, `+`,
  `-`, `*`, `/`, `%`, `->`, `=>`, `:`, `!`, `=`
- newlines
- trivia: spaces, tabs, comments when comments are specified
- end of file

Lexing principles:

- Source text is UTF-8.
- Tokenization should be deterministic and mostly context-free.
- String literal contents should be represented as source slices where possible.
- String interpolation should be tokenized in string mode without allocating
  concatenated strings.
- Diagnostics must preserve byte offset, line, and column information.
- The compiler must not normalize source text before tokenization.

`Text` stores validated UTF-8 bytes and `text -> each scalar { ... }` decodes
them into `CodePoint` values. `CodePoint` is a distinct unsigned 32-bit Unicode
scalar type: its valid values are `U+0000..U+D7FF` and `U+E000..U+10FFFF`.
Iteration advances by one UTF-8 sequence, not one byte or one user-perceived
grapheme cluster. Malformed, truncated, overlong, surrogate, and out-of-range
sequences trap at the safe runtime boundary. Explicit `CodePoint(integer)`
conversion performs the same range and surrogate checks; a floating-point
source is rejected. Arithmetic is not
defined directly on `CodePoint`; convert to `UInt32` first when numeric work is
intentional. This restriction also applies when a declared function input
supplies `CodePoint` as the expected type of an arithmetic argument.
Equality and ordering comparisons remain available for lexer
classification.

`Text` also exposes explicit UTF-8 byte operations for lexer and source-map
work. `text -> len` returns `UIntSize` byte length, `text -> byte(index)` returns
a bounds-checked `UInt8`, and `text -> slice(start, length)` returns a borrowed
`Text` view. A computed byte index, slice start, or slice length must be
`UIntSize`; an integer literal is checked in that argument context. Nested
conversions such as `slice(UIntSize(1), UIntSize(2))` keep their own argument
lists, so the two conversions each receive one argument. `byte` requires
exactly one argument and `slice` exactly two; arity is checked before argument
types. Slice offsets are byte offsets and both ends must lie on UTF-8
scalar boundaries; splitting a continuation sequence traps. Thus byte scanning
is explicit while every value that retains the `Text` type remains valid UTF-8.

On Windows and the browser target, a failed `Text.slice` check reports the
enclosing function identity followed by one of `text_slice_start_bounds`,
`text_slice_length_bounds`, `text_slice_start_utf8_boundary`, or
`text_slice_end_utf8_boundary` before trapping. This diagnostic identity does
not include LLVM basic-block names or ordinals: those are private backend
details and can differ between the bootstrap and self-host compilers. Windows
writes the diagnostic to standard error without a trailing newline. Bounds
checks identify the source function declaration, retaining its namespace and
method owner; generic specialization does not add backend type numbers to this
identity. Bounds
checks precede UTF-8 boundary checks; the start boundary precedes the end
boundary. A checked heap-allocation guard uses the same source function
identity followed by `allocation_failed`. It checks the nullable allocation
before initializing or publishing its payload; private LLVM block names and
ordinals do not participate in this diagnostic. Other trap diagnostics retain
their existing contracts.

Async function context storage and live-value spill frames use that same
checked-allocation decision before storing state or live values.

The self-hosting syntax substrate defines `SourceSpan { fileId, start, length }`
with `UIntSize` byte offsets and `SyntaxToken { kind, span }`. Byte offsets are
shared across tokens, CST nodes, diagnostics, and source maps so Unicode column
rendering can be derived without destabilizing stored spans.

A nonempty CST recovery range retains its first consumed token, including a
skipped error range that precedes any matched token. Later matches do not replace
that origin. Its token range must remain inside the lexed token array, and skipped
tokens are counted once. Diagnostic tree traversal retains these bounds without
changing a rejected parse into an accepted compilation.

## Arena Storage

`Arena(initialCapacity)` creates a unique owned byte arena. It is a three-word
handle containing a backing pointer, used byte count, and capacity. `box T`
remains different and always means an individually owned heap allocation;
ordinary structs remain inline values.
Arena growth, including growth triggered by `materialize`, traps on allocation
failure before copying used bytes, releasing old backing, or changing the
arena's pointer and capacity.
Where the target reports runtime diagnostics, Arena argument, alignment,
overflow, and byte-access failures use stable codes such as
`arena_alignment_not_power_of_two`, `arena_load_bounds`, and `arena_store_bounds`,
prefixed by the source function identity. Internal LLVM block numbers do not
form part of those codes.
Boxed values use the same canonical size and alignment as inline values of
their element type, after declared collection shapes have been registered.
Aggregate alignment follows its fields independently of its total byte size.
Declared enum payload sizes and collection element layouts use that same
canonical calculation in dependency order. Descriptor identities are registered
before their element metadata; declared by-value cycles remain invalid.
Declaration order does not affect payload word counts or nested aggregate padding.
For built-in types, `box` accepts `Int`, `Bool`, and `Text`. Other
built-in types, including `Int8` and `UIntSize`, are rejected at the
`box` expression. Eligible declared struct and enum types can also be boxed;
the compiler's type registry decides their eligibility. Boxing transfers owned
operand storage into the new box; the source cannot retain a second owner.
Readonly inputs may supply copyable values, but borrowed owned storage cannot
be transferred into a box. Fixed inline storage keeps its value-copy contract.
Arrays and dictionaries and `BitSet<N>` are not boxable, including fixed, dynamic, and bounded storage forms.
Instantiated built-in generic types such as `Option<T>`, `Result<T, E>`, and
`Set<T>` are likewise absent from the registered box types.
In a generic function, a readonly `box T` input infers `T` from the boxed
element. A `box T` return is resolved after specialization against the same
registered box types; a generic signature does not make an otherwise ineligible
element boxable. A function can construct and return a fresh box for an eligible
specialized element. Type-generic `move` inputs are validated after type
substitution with the same owned-container or user-value restrictions as
concrete `move` inputs, for both primary and additional parameters.
The boxed element contract also applies through supported enclosing wrappers,
including `Option<box T>` and `ref box T`. Inference preserves the declared box
layer and does not insert a heap allocation for an unboxed argument.
The standard runtime identities excluded from boxing are
`sys.file.{File, FileWriter, SourceText, AtomicReplaceRequest}`,
`sys.process.Command`, `std.path.{Path, Style}`,
`std.directory.{Raw, Entry, RawResult, ReadResult}`,
`sys.directory.kind.Kind`, and
`sys.input.mouse.{Event, Kind, OverflowPolicy}`.

```sollang
Arena(4096) => syntax!
syntax! -> alloc(24, 8) => nodeOffset
syntax! -> store(nodeOffset, UInt8(1))
syntax! -> load(nodeOffset) => tag
syntax! -> used => bytesUsed
syntax! -> reset
```

- `alloc(bytes, alignment)` requires a mutable arena, accepts `Int` or
  `UIntSize`, validates non-negative sizes and a nonzero power-of-two alignment,
  and returns an aligned `UIntSize` offset.
- Offsets stay stable when the arena grows because they are relative to the
  backing block rather than raw addresses.
- Growth selects at least `max(capacity * 2, requiredEnd)`, copies only used
  bytes, and immediately frees the previous block.
- `store(UIntSize, UInt8)` and `load(UIntSize)` perform bounds checks against
  used bytes. Raw pointers are not exposed in safe Sollang.
- `reset` retains capacity and sets used bytes to zero. Existing offsets become
  logically invalid; subsequent checked access is relative to the new contents.
- `Arena` is affine: readonly borrowing, `mut Arena`, and `move Arena` follow the
  ordinary ownership rules. Final drop frees the current backing block exactly
  once. Individual arena allocations are never freed separately.
- `deferredText -> materialize(arena!)` formats into one contiguous arena
  allocation and returns an ordinary non-owning `Text` view. Interpolation
  holes have already been evaluated once in source order; materialization only
  formats their retained values. The byte total and resulting arena offset
  are checked for unsigned overflow before choosing capacity or copying bytes.
- A materialized `Text` borrows its arena owner. While that view is live,
  `alloc`, `store`, `reset`, move, and drop of the conflicting arena are
  rejected. Passing the owner to any `mut Arena` parameter is likewise rejected
  because that callee may grow or rewrite the backing block. The loan ends at
  the view's last reachable use and propagates through functions that return
  the view on both the bootstrap and self-host ownership paths.
- Immediate sinks consume deferred interpolation directly and do not
  materialize. The explicit boundary is for storage, return, indexing, or code
  that intentionally fixes allocation timing and lifetime.
- Named bindings are storage boundaries, including a user-defined block's
  result and a producer-local binding of its yielded callback result. Inlining
  a block does not turn deferred interpolation into an ordinary `Text` view.
  Materialize in an explicit arena before crossing those boundaries. A block
  that never invokes its callback and returns ordinary `Text` does not inherit
  the unused callback expression's deferred representation.
- Storage includes array elements, product and struct fields, dictionary keys
  and values, and collection insertion or assignment. An unmaterialized
  interpolation in those positions is a semantic error before LLVM emission;
  the compiler must not allocate hidden backing storage. Materialize once into
  an explicitly owned arena, then store the resulting borrowed `Text` view.
- The native targets currently support arenas. Browser wasm remains blocked by
  its existing no-heap runtime boundary.

## Memory-Mapped Bytes

Native Sollang programs can map a file directly as an owned byte view:

```sollang
map read "huge.dat" at 4_000_000_000 for 64_000_000 => data
map write "index.dat" size 10_000_000 => output!
42 => output![0]
output! -> flush
```

- `map read` produces immutable `MappedBytes`; `map write` produces
  `MutableMappedBytes` and therefore requires a mutable owner binding such as
  `=> data!`. A write map bound to an immutable name is rejected at that name.
  The same binding rule applies when a call is typed as `MutableMappedBytes`.
  A function may return either mapped type. The returned map retains its
  aggregate value and can be used by the caller; a mutable result still
  requires a mutable binding at the call site.
  An indexed mapped byte used inside text interpolation has type `UInt8`;
  its load checks the mapped length before reading the byte. A non-literal
  mapped index must be `UIntSize`, including inside text interpolation.
  An invalid unary operand in an index expression is diagnosed before the
  index type; for example, `-UIntSize(1)` fails the signed-numeric operand rule.
  In interpolation expressions, unary `-` accepts signed `Size` values.
  Nested numeric conversions used by unary or binary expressions retain their
  target width in both entry and function bodies.
- The path expression must have type `Text`. The compiler checks this at the
  path expression before forming the mapped value producer; a non-`Text` path
  reports `map path must be Text` at the path's source location.
- The `at` and `size` contexts infer integer literals as `UInt64`; `for` and
  mapped indices infer literals as target-sized `UIntSize`. Explicit constructors
  remain valid, and `_` may separate decimal digits. Non-literal `at` and
  `size` values must be `UInt64`; non-literal `for` values must be `UIntSize`.
  The compiler reports a mismatch at the clause value before lowering the map
  producer.
- `at ... for ...` maps a view without loading the whole file. The runtime
  aligns the operating-system view down to its required granularity while the
  language-visible view begins at the exact requested byte offset.
- Indexing and assignment are bounds checked and yield/accept `UInt8`.
  `len` returns `UIntSize`, `each` iterates bytes, and mutable `flush` requests
  synchronous writeback.
- A mapped view is affine. Leaving its owning scope unmaps the underlying view
  exactly once; copying a mapped owner is not allowed.
- The compiler represents a map expression as one value producer whose path is
  the first operand. Present clauses follow it in source order. `at ... for ...`
  is an inseparable pair; `size` is accepted only by `map write`. A
  `map read ... size ...` expression is rejected at the `size` keyword during
  parsing. A map binding must retain that exact producer and its `MappedBytes`
  or `MutableMappedBytes` identity. An enclosing function body can share the
  map expression's AST index
  but does not count as another producer. Compiler validation rejects a missing
  producer, a path value used as the owner, a mismatched clause chain, or a
  mismatched mapped type before LLVM
  emission. Mapped `flush` retains its runtime identity only for a
  `MutableMappedBytes` receiver; a lexically declared function named `flush`
  remains an ordinary user function.
- Windows x64 and Linux x64 use their native mapping APIs. Browser wasm rejects
  `map` because it has no corresponding host-file mapping primitive.

## Process Arguments

Native entry points expose their launch arguments through the standard-library
property `sys.process.arguments`:

```sollang
import sys.process as process

process.arguments => args
args -> len => count
args[1] => sourcePath
args -> each argument {
    "argument = $argument" -> println
}
```

A block function with a non-`Unit` result may appear before another block stage.
The previous result becomes the next source directly; no source-visible
temporary binding is introduced:

```sollang
5
    -> map { it * 3 }
    -> tap { "mapped=$it" -> println }
    -> filter { it > 10 }
    => result
```

Every stage uses ordinary function lookup and the declared source, callback,
and result types. `map`, `tap`, and `filter` are examples of user-defined names,
not keywords or compiler intrinsics. An intermediate `Unit` block is rejected
because it has no value to feed into the following stage.

Generic block types are specialized from the ordinary input before either the
function's `yield` sites or the caller body are checked. For example,
`block items: [T; ~]` becomes `[Int; ~]` when an `Int` source fixes `T = Int`.
The caller body cannot feed constraints back into that choice.

`Arguments` is a copyable, process-lifetime, read-only view rather than an owned
`[Text; ~]`. Its `len` and index use `UIntSize`; indexing returns borrowed
`Text`; `each` binds `Text`. The first item is the executable name supplied by
the host and must not be treated as a canonical or security-checked path.
The same index type and borrowed `Text` result apply inside `$(...)` string
interpolation; invalid index types are rejected before LLVM emission.

Passing, returning, capturing, or storing an `Arguments` value copies the view,
not its argument strings. It can be used as a primary or additional function
input, a generic value, an aggregate field, or a branch result without `move`.
On Windows, the managed and self-host call ABI represents this view with an
`i64` count snapshot; element storage remains owned by the process runtime.
Forwarding the view adds no allocation or cleanup obligation.

On Windows, Sollang uses the operating system's Unicode command-line parser and
converts each UTF-16 item to validated UTF-8 storage retained until program
exit. The complete argument snapshot is published only after every conversion
succeeds. If parsing, allocation, or conversion fails, the runtime releases
partial storage, exposes an empty argument view, and preserves a failed process
status through normal main completion (exit code 1). That storage is released
exactly once by the runtime. On Linux, the
native `argc`/`argv` entry ABI supplies stable byte spans directly. Browser wasm
does not currently define host process arguments and rejects the property.

Argument setup and its allocation helpers are emitted only when the program
actually references `sys.process.arguments`, preserving allocation-free LLVM
for programs that do not use this host capability.

Environment lookup uses the same module and returns an option so a present
empty value is distinct from a missing name:

```sollang
process.environment("LLVM_ROOT") -> when {
    Option<Text>.None => "LLVM_ROOT is not set"
    Option<Text>.Some(path) => path
} => llvmRoot
```

The input name must be valid UTF-8 without an embedded zero byte. The returned
`Text` is a borrowed process-lifetime view. Linux borrows the stable `getenv`
storage because safe Sollang currently has no environment mutation API. Windows
queries the Unicode environment, converts a present value to UTF-8, retains it
in a runtime-owned allocation list, and releases the list at process exit.
Repeated Windows lookups may retain duplicate converted values until exit; a
future cache may deduplicate them without changing source semantics.

Lookup allocation or encoding failure traps rather than being reported as
`None`; `None` means only that the variable is absent. Browser wasm rejects
environment lookup until a host capability is explicitly supplied.

## Structured Child Processes

An owned `sys.process.Command` executes one program directly without invoking a
shell. `spawn` consumes its configuration and returns the running affine
`Child`; `wait` consumes and reaps that child:

```sollang
import sys.process as process

process.command("clang") => command!
command! -> arg("module.ll")
command! -> arg("-o")
command! -> arg("module.exe")
command! -> workingDirectory("build")
command! -> spawn -> when {
    Result<process.Child, Text>.Ok(child) => child -> wait
    Result<process.Child, Text>.Err(error) => Result<process.ExitStatus, Text>.Err(error)
} => result
```

The primary signatures are
`move Command -> Result<Child, Text>` and
`move Child -> Result<ExitStatus, Text>`. The command's first
owned argv item is the program path or search name and every remaining item is one literal argv entry;
spaces, Unicode, quotes, and backslashes are not reparsed as shell syntax.
`Ok(status)` represents normal termination; `status.succeeded` and
`status.exitCode` expose intent without treating an unlabelled integer as a
process object. A successfully spawned child also contains a `ProcessId` domain
value. `child -> id` observes it without consuming the affine child, and
`processId -> asUInt64` exposes its positive numeric representation. Both are
pure field projections: they perform no host call, allocation, resource copy,
or dynamic dispatch. The native ownership token remains distinct from this
identifier; on Windows it is a process handle and the PID is captured once with
`GetProcessId`, while Linux uses the spawned PID as both native token and
identifier. `ProcessId` is observational data rather than an ownership or
signalling capability, and its number may be reused by the host after the child
is reaped. An unconsumed `Child` remains attached to its lexical owner;
scope exit kills and reaps it before releasing the platform handle or PID.
`child! -> kill` mutably borrows that owner and requests forced termination
without waiting, reaping, closing, clearing, or copying its native token.
For attribution use `child! -> requestKill`, which returns
`Result<KillRequest, Text>`. The `Accepted` variant reports a successful
operating-system request against the direct child. `AlreadyTerminated`
reports that an earlier observation already reaped the child and no new host
call was made. Neither reply establishes what caused the exit or that any
descendant exited. A terminal observation and the result of a termination
request are independent. `kill` discards this distinction and returns
`Ok(Unit)` in both cases.
Windows uses `TerminateProcess`; Linux sends `SIGKILL`. Success means that the
host accepted the termination request, not that terminal state has already been
observed. `tryWaitTermination(mut)` or `wait(move)` remains the single reap
authority. `tryWaitTermination` returns `Ok(None)` while the process is live,
`Ok(Some(TerminationStatus.Exited(ExitStatus)))` for ordinary exit, and
`Ok(Some(TerminationStatus.Signaled(SignalStatus)))` for POSIX signal exit.
`SignalStatus.signalNumber` preserves the exact host signal; observing it clears
the native token and caches both the terminal kind and number so repeated polls
never reap twice. The older `tryWait(mut)` is a compatibility projection over
that same observation and maps `Signaled` to `Err("signal")`; it does not issue a
second host poll. A terminal state already cached by either poll makes a later `kill` an idempotent
success without another host call. An invalid token or rejected request returns
`Err("kill")` and leaves the owner available for a later wait or lexical cleanup.
`Child.waitUntil(move self, deadline, interval)` transfers the child to an
asynchronous task that requires `Process` and `Clock`. The task returns a
`TimedWait` containing the original owner and a public `WaitOutcome`.
A zero interval gives `InvalidInterval` before observing the child.
A foreign deadline gives `ClockError(DifferentClock)`. After validation
a terminal observation takes precedence over an expired deadline.
`Terminated` carries the cached termination status. A live process at the
deadline gives `TimedOut`. A polling failure gives `WaitFailed`.
After a live poll the task sleeps for the smaller of the interval and the
sampled time remaining. A timeout never asks the host to kill the child.
The caller can consume the result with `intoChild` to retry, inspect or reap
the child. Dropping the owner retains ordinary child cleanup.

After `wait(move)`, a second use is a compile-time ownership error with guidance
to retain a returned owner, borrow before moving, or create a new owner.
`Err("spawn")`, `Err("kill")`, and `Err("wait")` distinguish host launch and
process-operation failures. `Err("signal")` remains only on the compatibility
`tryWait`/`wait` surface; typed nonblocking consumers use `Signaled`. The argv owner remains valid and is dropped normally after
the runtime call; the `Command` itself is consumed. `statusToFile` has the same
result contract while directing standard output to an explicit path. The raw
`run` and `runToFile` intrinsics are compatibility boundaries for the current
self-host compiler and are not the preferred user vocabulary.
On Windows, `statusToFile` and `Input.File`/`Output.File` require a nonempty
UTF-8 path without embedded NUL, convert it to UTF-16, and open the selected
file with `CreateFileW`. An invalid path fails the process operation before
launch. The `Null` stream uses the ASCII `NUL` device name.

`workingDirectory(path)` mutates only that `Command` instance and configures
the child's initial directory. It does not change the parent process directory
and does not reinterpret the command program as relative to the child
directory. Independent commands may therefore be prepared and spawned without
a process-global directory race. Windows supplies the directory directly to
`CreateProcessW`; Linux supplies it through the `posix_spawn` file-action set.

`stdin(Input)`, `stdout(Output)`, and `stderr(Output)` also mutate only that
`Command` instance. `Input` and `Output` are distinct directional types; their
current variants are `Inherit`, `File(Text)`, and `Null`. The inherited defaults use the
ordinary allocation-free stdio path. A file variant opens a temporary parent
handle, supplies it only to the selected child descriptor, and closes the
parent copy immediately after spawn. Windows selects the three handles passed
to `STARTUPINFO`; Linux attaches guarded `posix_spawn` `dup2` and close actions
for descriptors 0, 1, and 2. Neither platform temporarily replaces a parent
descriptor. `Null` uses `NUL` on Windows and `/dev/null` on Linux without
changing a parent stream. Use `spawnPiped` for all three live channels.
On Windows, selecting process execution also selects the configured stdio
runtime body, so its `CreateFileA` declaration is required even when the current
command uses only inherited streams. This is compile-time capability closure;
it does not open a file on the inherited fast path.
`statusToFile(path)` is the compatibility spelling for an explicit stdout file
override. It retains the configured stdin and stderr policies; only the
Command's stdout policy is replaced by the supplied path.

Use `spawnPiped` for live input and output on native targets. It consumes a
command whose three directional settings are `Inherit` and returns
`Result<PipedChild, SpawnError>`. A file or null override gives `StdioConflict`
before any pipe opens. Endpoint setup can give `PipeFailed`. If the host cannot
start the child, the result is `LaunchFailed`. A failed launch releases both
ends of each open channel. A successful launch releases the parent's copies
of the child ends. Only the direct child and the three parent ends transfer to
the caller. All four owners are affine.

`PipedChild.standardInput.writeRange` borrows a byte array and accepts an offset
and count. It reports `Written(n)`, `Pending`, `Closed`, `InvalidRange` or
`Failed`. Check the offset against the array length and the count against the
remaining length before computing an address. `Written(n)` may be shorter than
the requested count. Advance by exactly `n`. Both `streams.standardOutput`
and `streams.standardError` support `readInto` with a mutable byte array.
`Data(n)` replaces only the first `n` bytes. `Pending` means the channel is
still open. `Eof` ends that stream. An empty in-range operation always
succeeds with a zero count and does not probe the peer. A closed input peer
cannot terminate the caller with SIGPIPE. These operations require `Process`
and never change the parent process's standard descriptors.

`closeInput(move self)` releases the write end and returns the original
`ChildStreams`. Its child remains available for polling, termination and
waiting. Closing one stream never consumes the other two owners. Service
both readers while the child can produce output. Waiting first can deadlock
once a pipe fills. Windows restricts handle inheritance to the standard
handles on the pipe-enabled launch path. Linux keeps new endpoints
close-on-exec and maps the three child ends to descriptors 0 through 2.

After closing input, use `ChildStreams.collectUntil(deadline, policy,
cancellation)` for an asynchronous bounded drain. `CollectionPolicy` supplies
a positive polling interval, per-stream limits, a shared `totalBytes` budget
(up to 2,147,483,647 bytes), and a separate `drainGrace`. Zero storage is
valid. Each poll reads at most 4096 bytes per open stream, stdout first,
then stderr, and polls the direct child. It discards excess bytes while
draining and marks each stream that lost bytes as truncated. `eof`, `failed`,
and `truncated` are independent. A terminal child and EOF on both channels
complete collection before a concurrent cancellation or timeout.

For cancellation that can change during a drain, start with `beginCollect`
and pass a fresh `std.io.async.Cancellation` to each `Collector.poll`. Poll
again on `Progress`, suspend for at most the returned duration on `Delay`,
and call consuming `finish` on `Done`. An early finish returns the same
collector in `Err`. The asynchronous convenience method uses its starting
cancellation value throughout.

Timeout, cancellation and a channel error request a stop once. A separate
monotonic deadline bounds further draining even when an inherited writer
keeps a pipe open. `Collection.reason` reports why collection stopped,
`stop` reports the request, and `termination` contains only an observed
direct-child outcome. `Drain.GraceExpired` can coexist with a reaped child.
`Descendants.WritersMayRemain` reports open channels after that child exited.
`NotTracked` makes no claim about descendants. No descendant is targeted.
Invalid policy, clock or wait failures return the owner without waiting
indefinitely. Use `intoChild` to resume observation or let the normal
attached-child drop rule apply.

`collect(CaptureLimits)` consumes a `Command` and returns
`Result<CapturedOutput, Text>`. `CaptureLimits.standardOutputBytes` and
`standardErrorBytes` are mandatory independent byte limits. Collection retains
the command's configured stdin policy and replaces stdout and stderr with
private child-only pipes. Both pipes are drained concurrently while the child
runs. Bytes beyond a limit are still drained and discarded;
`standardOutputTruncated` or `standardErrorTruncated` records that loss. The
retained `standardOutput` and `standardError` values are raw growable byte
arrays, so text decoding and malformed-byte policy remain explicit at the call
site. `status` records the same `ExitStatus` domain value as `wait` and
`Command.status`. Pipe creation, reader threads, and capture allocation are
capability-selected and absent from commands that use the ordinary
spawn/status path. There is no unbounded convenience overload. Example 1182
writes a pipe-filling stderr sequence before stdout and verifies concurrent
draining and truncation on managed and self-host Windows/Linux targets.
Capability selection follows the resolved process intrinsic rather than the
spelling `collect`; an unrelated instance method with that name does not emit
pipe or reader-thread runtime.

`setEnvironment(name, value)`, `removeEnvironment(name)`, and
`clearEnvironment` mutate only the `Command` instance. Edits are ordered and
the last edit for a platform-equivalent key wins. Clearing removes prior edits,
disables parent inheritance, and allows later sets to construct a minimal child
environment. The parent environment is never modified. With inheritance and no
edits, Windows passes a null environment pointer and Linux reuses `environ`, so
the common path performs no environment copy or allocation. A customized
Windows launch uses case-insensitive key matching, a
`CompareStringOrdinal`-sorted UTF-16 double-NUL block, and
`CREATE_UNICODE_ENVIRONMENT`; Linux supplies a merged zero-terminated
`char **` to `posix_spawnp`.

Windows strictly converts UTF-8 entries to UTF-16, applies the Microsoft argv
quoting rules, retains one process handle, and validates both wait and exit-code
reads before closing it. Linux creates temporary zero-terminated argv storage,
calls `posix_spawnp`, and retries interrupted `waitpid`; an unrecoverable wait
failure kills and reaps before returning `Err("wait")`. Browser wasm rejects
the capability until a host process interface is supplied. Examples 87 and
1132-1133 verify synchronous compatibility, positive identifier observation,
explicit wait, missing-executable spawn failure, and scope-drop cleanup on
Windows and Linux. Example 1160 additionally executes the same binary as a
child and proves that a relative file becomes visible through the configured
child directory.

## Owned Portable Paths

`std.path.Path` owns its UTF-8 byte storage rather than borrowing a `Text`.
The representation carries an explicit `Style.Posix` or `Style.Windows`, so a
cross-compiler applies the target's lexical path rules instead of silently
using the host operating system:

```sollang
import std.path as path

"src//compiler/./../main.slg" -> path.fromText(path.Style.Posix) => source!
source! -> path.normalizeConfined => normalized!
normalized! -> when {
    Ok(value) => value -> path.equalsText("src/main.slg")
    Err(error) => false
}
```

`normalizeConfined(move Path)` is purely lexical and performs no filesystem
access. It removes repeated separators and `.` components, resolves `..`, and
returns `Err("path escapes root")` rather than allowing a parent component to
cross the starting root. Windows drive roots and UNC server/share roots are
preserved; an incomplete UNC prefix is rejected. `join(move Path, Text)` accepts
only a relative child and rejects an absolute child instead of discarding the
base path. `byteCount`, `equalsText`, and `isAbsolute` borrow the Path.

Path bytes use a dedicated canonical `[UInt8; ~]` type identity. `Path`,
`Style`, and their byte-buffer identity are reserved standard-library IDs, so
adding the module cannot renumber unrelated user nominal or parametric types.

`path.nativeStyle()` is a zero-argument target constant, not a host query. It yields
`Style.Windows` for a `windows-x64` compilation and `Style.Posix` for Linux and
wasm targets, even when the compiler itself runs on another operating system.
It is valid in ordinary functions and requires no `File` capability. Arguments
are rejected before code generation. Only the intrinsic declaration in
`std.path` has this behavior; a user function named `nativeStyle` retains its
declared return type and body.
`Path.mapSource` borrows the Path bytes and returns the same affine
`SourceText` mapping as `mapText(Text)`, but first requires the carried style to
match the compilation target:

```sollang
import std.path as path
import sys.file as file

"src/main.slg" -> path.fromText(path.nativeStyle()) => sourcePath
sourcePath -> mapSource => source
source -> len -> println
```

The Path owner remains valid and is dropped independently; the returned
`SourceText` owns only its native mapping. A style mismatch traps at the
intrinsic boundary instead of interpreting target syntax with host rules. This
provides the ownership-safe bridge needed for deterministic directory discovery
to feed compiler source loading without rebuilding every entry name as Text.
On Windows, `mapText` and mapped-byte file opens validate UTF-8, reject an
embedded NUL, convert to UTF-16, and use `CreateFileW`. Their bounded native
path buffer holds at most 259 UTF-16 code units plus the terminator; conversion
or length failure occurs before any file effect. This limit is separate from
the owned-file Text path limit of 259 UTF-8 bytes.

On Windows and Linux, opening an existing empty file with `mapText` or
`mapSource` returns a `SourceText` of length zero. Its empty slice is valid.
The runtime closes the file without creating a mapped region, so dropping
the source requires no unmap. An open or size query failure still traps.
An ordinary `map read` or `map write` requires a nonempty byte region.

## Deterministic Directory Snapshots

Directory enumeration and creation require the `File` effect. This includes
`std.directory.readRaw`, `readRawSnapshot`, `read`, and `create`; an ordinary
function calling any of them must declare `uses File`. Main retains its
implicit authority, and pure path transformations do not acquire this effect.

`std.directory.read(Path)` returns an owned `ReadResult`. A successful snapshot
contains independently owned `Entry` values with an owned basename `Path` and a
`Kind` of `File`, `Directory`, `Symlink`, or `Other`:

```sollang
import std.path as path
import std.directory as directory

"src" -> path.fromText(path.Style.Posix) -> directory.read -> when {
    Ok(entries) => entries -> each entry { entry.name -> path.byteCount }
    Err(error) => error -> println
}
```

The native runtime excludes `.` and `..`, orders names lexicographically by raw
UTF-8 bytes, closes the operating-system directory handle before returning, and
serializes the result once into an owned snapshot. The standard-library layer
then gives each entry its own byte buffer, so neither entries nor paths borrow a
native enumeration buffer. Ordering is therefore reproducible even though the
operating system does not promise enumeration order. Windows and Linux support
the operation; browser wasm rejects it until a host filesystem capability is
provided. The supplied `Path.Style` must match the target path syntax.

`std.path.Path.query` adds target-native canonical resolution, file/directory kind,
byte length, and nanosecond modification time. Lexical normalization remains a
separate operation and does not claim to resolve symlinks by itself. On browser
targets, the query returns `Err("path query capability is unavailable on browser targets")`
without attempting a host call.

`root -> queryBeneath(relative)` takes a `Text` and returns `Result<Info, Text>`
with the `File` effect. The caller chooses a trusted directory. The runtime
opens that directory once and looks up descendants relative to its handle.
Ordinary resolution of the trusted directory itself may follow links.
The child must be a nonempty native relative name of at most 32,767 UTF-8
bytes. Use a slash on Linux and a backslash on Windows. Empty components,
`.`, `..`, NUL, colon and the other separator are rejected. These checks
precede the platform call. An empty root is invalid and its bytes cannot
contain NUL.

The child lookup refuses symbolic links and Windows reparse points, even
when their targets are inside the root. On Linux it requires `openat2` with
beneath and no-link resolution, plus a readable `/proc/self/fd` entry.
Windows uses a counted name relative to a directory handle and rejects
reparse traversal. Both targets obtain metadata from the resulting handle
and close their handles before returning. A missing capability or failed
native lookup returns `Err("io")` on these targets. A valid browser request
returns the same explicit capability error as `query`.

`containsResolved` compares two independently resolved snapshots.
`queryBeneath` anchors the child lookup, but the reported name and metadata
can become stale. Neither operation authorizes a later open, write or
removal by name. Such operations must resolve the child again against a
trusted handle.

## Generic Binary Scalar I/O

`sys.file` provides a generic writer alongside the legacy sorted-Int64 demo
API.

The global `openWriter`, `closeWriter`, `openReader`, and `closeReader` wrappers
are valid only in user `main`; an ordinary function call is rejected before
LLVM generation. Scalar `write<T>` remains available in ordinary functions with
the `File` capability. User functions with the same unqualified names and the
separate owned-file APIs do not acquire this global-wrapper restriction.

```sollang
import sys.file as file

"values.bin" -> file.openWriter
UInt8(65) -> file.write
UInt16(258) -> file.write
Float32(1.5) -> file.write
file.closeWriter
```

`write<T>` is monomorphized for `Bool`, `CodePoint`, the fixed-width signed and
unsigned integers, `Float32`/`Float64`, and target-sized `Size`/`UIntSize`.
Unsupported values such as `Text`, arrays, dictionaries, boxes, and arbitrary
structs are rejected rather than dumping pointer-bearing in-memory layouts.

The current native targets are little-endian, and scalar files use the exact
little-endian bit representation and byte width of the specialized type. A
generic write flushes the legacy Int64 record buffer first so mixing old and new
calls cannot reorder bytes. I/O failure follows the existing fail-fast runtime
status path.
On native targets, a fail-fast writer error terminates with process status `1`
without executing subsequent source statements. This behavior is independent
of the enclosing function's return type; typed reads retain their `Result`
errors.

The reader uses explicit zero-input type application and call syntax:

```sollang
"values.bin" -> file.openReader
file.read<UInt16>() => value
file.closeReader()
```

Its type is `read<T>: -> Result<Option<T>, Text>`. `Ok(Some(value))` is a full
scalar, `Ok(None)` is clean EOF, and `Err("truncated")`, `Err("invalid")`, or
`Err("io")` distinguish partial data, invalid `Bool`/`CodePoint` encodings, and
host failures. The supported specializations and exact native byte layouts are
the same as `write<T>`. Empty parentheses are required for zero-input calls.
Arbitrary structs still require an explicit
serialization contract rather than implicit ABI dumping.

## Explicit User-Value Serialization

`sys.file.BinarySerializable` is the standard opt-in contract for converting a
user-defined value into canonical binary data:

```sollang
import sys.file as file

struct Packet {
    first: UInt8
    second: UInt8
}

impl file.BinarySerializable for Packet {
    serialize: self -> [UInt8; ~] {
        [UInt8; ~] => bytes!
        bytes! -> push(self.first)
        bytes! -> push(self.second)
        bytes!
    }
}

Packet { first: 65, second: 90 }
    -> file.BinarySerializable.serialize => bytes!
```

An integer literal in a struct initializer inherits the declared integer type
of its field. This removes a conversion that repeats information already visible
in the declaration. The rule is literal-only: `first: 65` is context-typed as
`UInt8`, but an `Int` variable or arithmetic expression is not silently narrowed.
The compiler checks the literal at compile time, so `first: 256` is rejected as
outside `UInt8`'s `0..255` range. Explicit conversions remain available when a
runtime value intentionally crosses numeric types.
An out-of-range field literal reports its spelling, declared field type, and
that type's bounds rather than a generic field-type mismatch. A typed
nonliteral value that cannot match the field retains the field-type diagnostic.

The required signature is `serialize: self -> [UInt8; ~]`. The result owns its
storage. The implementation defines field order, framing, integer byte order,
version tags, and any validation metadata required by its format. The compiler
does not reflect over fields or copy a struct's target-dependent ABI layout.
Pointer-bearing values therefore cannot leak addresses or padding through an
implicit fallback. Callers explicitly write or otherwise consume the returned
bytes; decoding remains a separate format-specific contract.

Qualified calls to imported traits use static dispatch when the receiver has a
known concrete type. Both bootstrap and self-host compilers resolve the actual
implementation, including a trait imported through a module alias, and transfer
the owned byte result to the caller.

The asynchronous counterpart is a zero-input generic property as well:

```sollang
file.readAsync<UInt16> => pending
pending -> await => value
```

Its declared type is
`readAsync<T>: -> async Result<Option<T>, Text>`. It preserves the same EOF,
encoding, truncation, and I/O result model as `read<T>`, but the blocking host
file call runs on one shared native file worker. The Task leaves the ready
queue while its request is pending; completion returns it to the FIFO ready
tail. One worker serves all file Tasks, so the runtime never creates one OS
thread per read. Windows uses auto-reset request/completion events and Linux
uses `eventfd` plus `poll`; both feed the same target-neutral completion queue.

Cancellation consumes the Task immediately. A request already owned by the
worker keeps its control record until completion, then destroys its context
exactly once without waking a former waiter. Runtime shutdown drains canceled
requests, stops and joins the shared worker, and releases its native event
resources. Synchronous reads and reader open/close wait for already-submitted
asynchronous work before touching the shared cursor.

The compatibility reader still has one process-wide cursor, but new code can
use an affine native file owner and position-independent reads:

```sollang
file.openReadAsync("values.bin") => opening
opening -> await => opened
opened -> when {
    Ok(reader) {
        reader -> readAt<UInt16>(0) => header
        reader -> readAtAsync<UInt16>(128) => pending
        pending -> await => record
    }
    Err(error) => error
}
```

`openReadAsync(Text)` returns `Task<Result<File, Text>>`; `openWriteAsync(Text)`
returns the corresponding writer Task. The Task owns a copy of the path until
the worker completes. A successful `await` transfers the new native handle
into the Result, while failure and cancellation retain no handle.

`File` is non-copyable and closes deterministically at owner-scope exit.
`readAt<T>(UInt64)` and `readAtAsync<T>(UInt64)` never advance a shared cursor.
The asynchronous form duplicates the native handle into the Task, so the Task
and original File have independent, exactly-once close obligations. Windows
uses an overlapped offset and Linux uses `pread`; high-bit offsets unsupported
by the signed host APIs return `Err("io")`.

Writes use a separate affine capability so a read-only handle cannot be used as
a writer:

```sollang
file.openWrite("values.bin") => opened
opened -> when {
    Ok(writer) {
        writer -> writeAt(UInt16(513), 0) => inferred
        writer -> writeAt<UInt16>(1027, 3) => contextual
        writer -> writeAtAsync(UInt16(2049), 8) => pending
        pending -> await => asynchronous
        writer -> syncAsync => syncing
        syncing -> await => durable
    }
    Err(error) => error
}
```

`openWrite` creates or truncates the file. `writeAt(value, UInt64)` infers the
scalar type from `value`; the optional type argument gives an untyped literal a
context. The operation returns `Result<Unit, Text>` and succeeds only after the
entire scalar is written. It never advances a cursor and extends the file when
the offset lies beyond its end. Windows uses an overlapped offset and Linux
uses `pwrite` without append mode.
The synchronous operation also accepts a readonly `ref FileWriter` receiver.
It reads that receiver's handle without transferring ownership; explicit scalar
context applies to integer literals, while typed values and offsets retain their
own types and must match the selected scalar type and `UInt64`, respectively.

`writeAtAsync` has the same inference and explicit-context forms and returns
`Task<Result<Unit, Text>>`. Submission copies the scalar bytes and duplicates
the writer's native handle into the affine Task; it never borrows caller stack
storage or the original writer. Completion and cancellation therefore retain
independent exactly-once close obligations. The shared file worker dispatches
both reads and writes.

For `readAtAsync` and `writeAtAsync`, evaluate the receiver and all arguments
once in source order before submitting the new Task. An argument may await
another Task and run the scheduler; the new file Task must remain unpublished
until its argument values are available.

`syncAsync: -> async Result<Unit, Text>` is a durability barrier. It waits for
file data and metadata to reach the filesystem through `FlushFileBuffers` on
Windows and `fsync` on Linux. The operation owns a duplicate writer handle and
shares the same FIFO worker, so earlier submitted writes complete before the
barrier. Sollang deliberately calls this `sync`, not `flush`: random-access writers
have no hidden language buffer to empty. Deterministic scope drop closes the
original handle immediately and does not await Tasks because every pending
operation owns its own duplicate. A future IOCP/io_uring completion backend
remains before the general file-I/O gate is complete.

Compiler and cache code may use the synchronous `writer -> file.sync` barrier.
After the affine writer's scope closes, `file.AtomicReplaceRequest` passed to
`file.atomicReplace` publishes the staged path over the destination atomically.
Windows uses `MoveFileExW` with replace-existing and write-through flags; Linux
uses `rename` after `fsync`. Wasm reports `false` because it has no host
filesystem. The destination is therefore either the previous complete file or
the new complete file, never a partially written cache entry.

`file.createExclusive(path: Text) -> Int uses File` creates a new empty file
only when the path does not already exist. `file.removePath(path: Text) -> Int
uses File` removes a file without following a missing path into success. Both
return `1` for the requested change, `0` for the expected contention or
already-missing case, and `-1` for another failure. They reject an embedded NUL
or a UTF-8 path longer than 259 bytes before a filesystem effect. Windows
converts accepted UTF-8 file paths to UTF-16 for native create, removal, and
replacement so path queries and those file effects identify the same name.
Linux provides native implementations; Wasm returns `-1` without a host file
operation. A failed close after exclusive creation can return `-1` even though
the new path exists, so a caller using it as a claim must explicitly inspect
and reconcile that ambiguous failure.

Double-quoted UTF-8 literals decode `\n`, `\r`, `\t`, and `\\` in text
segments and support optional identifier and expression interpolation. Unknown
backslash sequences remain literal for backward compatibility:

A parenthesized interpolation must contain a non-whitespace expression and a
matching closing parenthesis. Empty and unterminated interpolation errors are
reported at the opening string token when the parser commits that expression,
before errors from later tokens. Each closed fragment uses the ordinary
expression grammar and must consume its entire input after leading and trailing
newlines. Fragment errors retain their own relative position and are wrapped
with the opening string position and original fragment text. Fragments are
validated in source order, so an invalid earlier expression precedes a later
empty or unterminated fragment. Raw strings do not interpret interpolation.

```sollang
"Hello World"
"Hello, $name"
"next = $(score + 1)"
"object = { name: $name, score: $score }"
"first\nsecond"
```

Interpolation is statically typed. Builtin values use target-neutral writers
selected from the expression result type; they do not first allocate a
temporary Text. `Int` uses decimal output and `Bool` uses the canonical
`true`/`false` spellings. The intended user-defined extension is a statically
dispatched `Display` trait that writes into an interpolation sink. There is no
implicit reflection, debug formatting fallback, or automatic heap promotion.
Formatting adapters/options may be added explicitly without changing the
default `$name` and `$(expression)` syntax.
An `if`, `when`, or enum-match result that flows directly into an immediate
interpolation consumer remains deferred across the control-flow join. Only the
selected arm writes its typed segments; the join does not first allocate or
copy a temporary `Text`. Arms may mix plain `Text` and deferred interpolation,
and nested selections retain the same behavior. Storing or returning deferred
interpolation still requires explicit Arena-backed materialization.
A `Text` block result, including a deferred interpolation's borrowed `Text`
segments, cannot outlive backing storage owned inside that block. Such an
escape is rejected before code generation. Materializing into an Arena owned
by the enclosing scope is valid; scalar values read from local storage remain
ordinary copied values and may be interpolated after the block.
An `each` role keeps the iterable's element type inside interpolation. A known
element type that cannot be displayed is rejected during semantic analysis,
before LLVM emission, with the string literal as the diagnostic location.
Stream callback roles keep the input type declared by the called stage, including
when a role is referenced only inside interpolation. The upstream element type
specializes generic callback inputs; the stream result constrains the output
type and does not replace a callback input type.

When either interpolation form reads a readonly `ref T` binding for a supported
interpolatable `T`, it formats the referenced value, not the reference address.
This value read applies equally in entry code, ordinary functions, nested
control regions, Arena materialization, and transient Text arguments; it does
not change the function's readonly pointer ABI or transfer ownership.
The output-runtime capability scan must select Int/Bool formatter definitions
from that same resolved value type, including the `ref T` value type. A scalar
print call without its matching runtime definition is invalid LLVM lowering.

The complete expression before a flow call remains its receiver inside
interpolation. For example, `$(outer.inner -> read)` statically dispatches
`read` on the type of `outer.inner`; `outer.inner` is not reinterpreted as a
qualified function name. This has the same allocation-free instance-call ABI as
the equivalent expression outside interpolation. Entry, named-function, and
nested-control lowering use the same interpolation call emitter; a deferred
instance call is not filtered out by a consumer-specific node-kind list.
An explicit nominal struct literal also remains a complete receiver inside
interpolation. In `$((Point { x: 5 }).x)`, the named type and field initializer
are checked before the field access, and the field's declared type determines
whether the resulting value can be displayed. The compiler emits the
constructed value before extracting the field.
The interpolation expression uses the surrounding module's namespace and
imports. For example, after `import sample.shapes as shapes`,
`$((shapes.Point { x: 5 }).x)` resolves the complete `shapes.Point` path to
the imported struct declaration. Parentheses around the constructor preserve
that receiver; they do not create an additional field access.
A complete module path such as `$((sample.shapes.Point { x: 5 }).x)` resolves
the same declaration without an import alias when that source is in the
compilation unit.
For an explicit nominal literal, duplicate field names are rejected first;
then each initializer is checked in source order for a declared field and a
compatible value. Required fields are checked after those initializers.
An initializer that is itself an expression is checked using its inferred
result type, including arithmetic results, before the constructed value is
emitted. A field type mismatch is a semantic error at that initializer.
An unknown nominal type is rejected at the literal's type name before LLVM
lowering or field access.
When that receiver is itself a call, its arguments and evaluation order remain
attached to that inner call; subsequent flow-call suffixes add only their own
arguments. Each successive target receives the preceding result and only its
own explicit arguments, including chains with three or more targets. Ordinary
nested argument calls retain their own argument edges. A flattened IR must
discover suffix identity from the complete parent/span relation before assigning
fixed-width operand slots. The callee name belongs to the parsed call target, not to the first
parenthesized expression within its receiver. The resolved flow-call result
type also selects the interpolation writer in entry, named-function, and
nested-control contexts; a negative `Int` result remains signed decimal text
rather than an unsigned bit-pattern rendering. An interpolation flow call with
no target matching its receiver is a semantic error before LLVM emission.
The `len` flow result retains the receiver-dependent type inside interpolation:
arrays, slices, dictionaries, and bit sets return signed `Int`, while `Text`,
`SourceText`, `Arguments`, and mapped bytes return `UIntSize`. Thus negating an
array length is valid and negating a text length is a semantic error.
The same receiver-dependent result applies to `capacity`: growable and bounded
arrays and dictionaries return signed `Int`, while `Arena` returns `UIntSize`.
The result retains its signedness inside interpolation even when LLVM stores
the capacity in a wider field.

Triple-quoted raw literals preserve quotes, backslashes, and `$` markers as
ordinary text. A multiline raw literal removes its opening newline, closing
newline, and the indentation shared with its closing delimiter:

```sollang
"""
JSON and paths need no escaping: C:\data\input.json
$(this remains text)
"""
```

The opening and closing delimiters must have matching indentation. Every
nonblank content line must include that indentation; embedded Sollang source
should then be indented normally relative to the delimiters:

```sollang
main {
    """
    main {
        7 => value
        value![0]
    }
    """ => source
}
```

Inline raw literals such as `"""a "quoted" path"""` are also supported.
The delimiter may contain more than three quotes when the content itself must
contain a shorter quote run; opening and closing delimiter widths must match.

Interpolation rules:

- `$name` inserts the current value of the binding named `name`.
- `$(expr)` inserts the value of a Sollang expression. Parentheses inside a
  single-quoted character literal do not change the hole nesting; escaped
  character delimiters remain part of that literal. The fragment lexer checks
  character scalar count and supported escapes. The outer ordinary-string
  lexical delimiter rules still apply.
- A bare `$name` resolves only a binding visible at that source position. A
  later declaration or a binding in another lexical scope cannot satisfy it.
  When its spelling starts with a shorter visible binding name, the diagnostic
  suggests `$(shorter)remainder` to make the boundary explicit; among visible
  prefixes, the longest one is used. An unresolved `$(expr)` name reports the
  ordinary unknown-binding diagnostic.
- A function name by itself in interpolation is not a function call. A
  function with an input requires call or flow syntax; a zero-input function
  requires parentheses. A local function has this diagnostic only where its
  declaring function's scope makes it visible. A visible binding of the same
  name takes precedence.
- Hole expressions follow ordinary evaluation order and enum payload ownership
  rules. A named owner transferred into an enum constructor is unavailable to
  later operands or arguments in the same hole, later holes, and subsequent
  statements. Reuse reports the ordinary unknown-binding diagnostic during
  semantic analysis, before LLVM generation.
- When an enum constructor copies borrowed fixed storage, the borrowed source
  remains available. A transferable owned-match payload follows the existing
  transfer and cleanup rules instead. Interpolation does not permit a
  move-consuming function call outside the allowed direct consumption forms.
- Interpolating an integer value uses its invariant decimal display form.
- `{` and `}` inside string literals are ordinary text characters.
- The older `{name}` interpolation form is removed from the preferred language
  surface because literal braces are common in JSON-like text, CSS-like text,
  blocks, and future dictionary/set syntax.

## Effect Sets And Capability Boundaries

Every function is pure by default. A function that performs an external effect
declares the required capability set after its return type:

```sollang
announce text: Text -> Unit uses Console {
    text -> println
}

archive path: Text -> Result<file.File, Text> uses File, Clock {
    path -> file.openRead
}
```

The initial closed set is `Console`, `File`, `Clock`, `Random`, `Process`,
`Environment`, and `Network`. Unknown or duplicate names are compile errors. Calling an
effectful function requires the caller to declare every callee effect, so the
set propagates through ordinary, local, generic, block, member, and imported
calls. `map` and mapped-view `flush` require `File` even though they are
language forms rather than ordinary functions. Map capability admission precedes
inference of its path, offset, length, and file size. `main` is the unrestricted root
capability boundary.

`sys.process.exit` requires `Process`, including calls on failure paths.
Its requirement propagates through helper functions like other callee effects.

A mapped-view `flush` has a `Unit` result and requires writable owner storage.
An unrelated type's same-named method does not discard this operation or replace
its receiver, result, or `File` requirement. Ordinary functions named `flush`
retain their own declared parameter, result, and effect contracts.

Bare `nowMillis`, `sleep`, `eprint`, and `eprintln` calls do not introduce
global runtime aliases. Resolve an explicit module-qualified declaration through
its normal visibility and capability checks; an unresolved bare spelling remains
an unknown direct-call or value-flow target.
An ordinary declaration may define `sleep`, `eprint`, `eprintln`, or `flush`.
Bare reserved function names, including `nowMillis`, are rejected during
declaration binding before their effect clauses and bodies. Names qualified by
an explicit path or a top-level namespace retain their full identity; a local
function still owns its bare declared name. Earlier declaration errors precede
later declarations, including local functions, before body diagnostics.
An ordinary function checks its statement body, then its local function bodies,
then its final value expression and return compatibility. Sibling local functions
and independent functions retain declaration order.
The current runtime aliases for random seeding/sampling and integer-file I/O
retain the internal visibility of their `sys.random` and `sys.file` wrappers.
Check that visibility before caller capabilities or operand expressions. The
root capability boundary in `main` does not grant access to internal functions.

Standard-library source authority comes from the selected standard-library
loader and is preserved through semantic preparation and committed call
resolution. A namespace spelling, import, or directly supplied source file
does not grant that authority.
Windows, Linux, and browser WebAssembly preparation retain the same selected
standard-library source range; target selection does not grant authority to
the user-source suffix or erase authority from the selected library sources.

During function declaration admission, a non-standard-library function whose
resolved name starts with `sys.` is rejected before its body is checked. The
current explicit trait-implementation exemption follows the trait declaration
identity; it does not grant standard-library source authority to that body.
Ordinary top-level names inherit the declaring namespace, explicit qualified
function names retain their complete path, and local names retain their lexical
scope. Thus `sysdemo` and `system` are ordinary namespace prefixes, and an
explicit `system.helper` declaration is not renamed by a surrounding `sys`
namespace. Type declarations alone do not constitute a forbidden function.

This source authority applies throughout a function's lexical body, including
intermediate bindings, assignments, nested control expressions, and generic
specializations. An intermediate statement cannot grant a main-only runtime
call that the function's final expression would reject.
For a committed call, check visibility, declared capabilities, and then the
main-only runtime boundary before diagnosing its operand expressions. Classify
runtime operations by the selected declaration and canonical owner; an ordinary
function with the same unqualified name does not acquire that restriction.
Native test compilation retains the selected standard-library loader's source
authority, excludes those sources from test selection, and leaves the generated
test harness outside the standard-library source range.

The native compiler checks declared closed capabilities against the committed
callee and nearest lexical caller. A missing-effect diagnostic selects the first
missing name in the callee signature and carries that capability to diagnostic
rendering; it must not assume every effectful call requires `Console`.
Canonical `sys.runtime` intrinsics retain their required capability when a
legacy declaration omits `uses`; a same-named ordinary function does not acquire
that capability. Unknown and duplicate closed names are rejected while binding
function signatures, including local signatures, before checking body calls.

`async` is intentionally separate: it describes suspension and scheduling,
not permission to access the clock, filesystem, console, or process state. An
async timer therefore declares both parts, for example
`delayed: -> async Int uses Clock`.

These six names are fixed external capabilities, not user-replaceable
algebraic operations. A normal `handle` role therefore cannot erase them and
make real I/O appear pure. Future handleable effects use separately declared
effect signatures and operations; only those operations may be discharged by
a matching lexical handler. The current implementation checks the closed
capability set and does not silently infer or erase authority.

The accepted user-defined surface keeps operation types inside a module-level
effect declaration and references that effect from `uses`:

```sollang
public effect Failure {
    fail message: Text -> Int
}

parse text: Text -> Int uses Failure {
    text -> fail
}
```

An imported declaration is named through its normal import alias, for example
`uses fx.Failure`. Inside a function, an unqualified operation such as `fail`
is selected only from that function's declared user effects. Ordinary lexical
functions keep precedence. An explicit `Failure.fail` call still requires
`uses Failure`; qualification does not grant an effect capability. Duplicate
operations, unknown effects, inaccessible imported effects, missing `uses`,
and ambiguous operations are compile-time diagnostics.

This surface is currently implemented as a self-host grammar, AST, symbol, and
semantic-analysis product. Reference-compiler parsing, canonical operation
type checking, lexical handler discharge, resumptions, and LLVM lowering are
not implemented yet, so user effect operations are not executable runtime
features at this stage.

## Output Surface Semantics

`sys.io.print` and `sys.io.println` are standard library functions. The compiler
globally aliases them as `print` and `println` before user code is analyzed. The
preferred source form is a value-flow call:

```sollang
"Hello, $name. square = $num" -> print
"Hello, $name. square = $num" -> println
"Hello, $name. square = $num" -> sys.io.print
```

The parenthesized forms remain valid and equivalent:

```sollang
print("Hello, $name. square = $num")
println("Hello, $name. square = $num")
sys.io.print("Hello, $name. square = $num")
```

The explicit zero-argument call `println()` emits one empty line without
requiring an empty string literal:

```sollang
"first section" -> println
println()
"second section" -> println
```

This call form is statement-only. It does not change the declared
`println value: Text -> Unit` function signature and does not apply to `print`.

Semantically, it resolves to:

```text
sys.io.print(utf8_output_expression)
sys.io.println(utf8_output_expression)
```

`print` emits exactly the requested text. `println` emits the requested text
followed by one platform line break; `println()` emits only that line break.

## Input Surface Semantics

`sys.io.readInt` is the first input function implemented through the standard
library and globally aliased as `readInt`. The preferred form mirrors output
value flow:

```sollang
"n = ? " -> readInt => n
"n = ? " -> sys.io.readInt => n
```

The parenthesized form is also valid:

```sollang
n = readInt("n = ? ")
n = sys.io.readInt("n = ? ")
```

Semantically, it resolves to:

```text
sys.io.readInt(prompt_text) -> Int
```

The current runtime accepts a decimal integer line from standard input. Input
failure or a non-integer input must affect the process exit code; it must not
silently fall back to an arbitrary value.

## Range Loops

The first loop form is implemented as the built-in block function `each`. The
preferred explicit item form is:

```sollang
1..9 -> each i {
    n * i => value
    "$n x $i = $value" -> println
}
```

When the item name is omitted, Sollang provides the default binding `it`:

```sollang
1..9 -> each {
    n * it => value
    "$n x $it = $value" -> println
}
```

The older compatibility spelling remains accepted:

```sollang
1..9 -> each i {
    n * i => value
    "$n x $i = $value" -> println
}
```

`break` exits the closest lexically enclosing loop and `continue` transfers to
that loop's next condition/iteration block. Both are statements without a
value. Using either outside a loop is a semantic error. A control transfer
drops every owned local created since the target loop was entered before the
LLVM branch is emitted; nested loops therefore clean up and target their own
innermost scope.

A single conditional transfer may use the guard-flow shorthand:

```sollang
inner! == 2 -> if continue
inner! == 3 -> if break
```

The condition must be `Bool`. This is exactly the braceless form of
`condition -> if { continue }` or `condition -> if { break }`; false continues
with the next statement. Sollang deliberately does not use `?` here because
postfix `?` already means typed `Result` propagation.

The self-hosted LLVM backend represents an early loop transfer as a dedicated
loop-exit IR node; guarded exits additionally carry their Bool condition. A
true guard branches through an explicit cleanup basic block while false reaches
the following statement. Region-local
dynamic arrays release their backing pointer; dictionaries release key and
value stores in reverse declaration order. The normal back-edge invokes the
same scope cleanup so every iteration has identical ownership semantics.

An explicit early return keeps Sollang's left-to-right flow:

```sollang
value -> return
return # Unit functions only
```

At the start of a statement, `return` requires a newline, a closing brace,
or the end of the input. A following expression, including one in
parentheses, is an error at its first token. To return a field value,
write `(holder).value -> return`.

The returned owner transfers to the caller. Every other active owned local is
dropped in reverse declaration order before the LLVM `ret` terminator. The
reference compiler supports scalar, aggregate, borrowed-reference, and Unit returns; the
self-hosted LLVM slice proves a scalar return from a structured region while
cleaning an owned array. Local functions may use the same explicit return form;
their local owners are cleaned before either an early or tail return. An owner
wrapped by value-preserving nodes and owning enum constructors is part of the
returned aggregate and is therefore excluded from cleanup on that return edge.
Explicit and tail returns resolve this transfer through the same compiler path.
Borrowed-reference returns preserve the caller's referenced storage while
dropping the callee's active owned locals before returning the reference pointer.
Generic signatures resolve nested type constructors in the declaration's generic
scope. Specialization preserves the declared return shape, including references
to growable arrays, and infers reference origins for the new function and its
nested local functions before validating their returns. Runtime intrinsic
admission validates the abstract signature before concrete calls are available.
General
moved-region paths remain part of the structured early-exit follow-up.

The loop variable is immutable for the iteration and scoped to the loop body.
Bindings introduced inside the loop body are also scoped to that body. The
current range direction is ascending only; if the start is greater than the end,
the loop executes zero times.

`fold` accepts an integer range or an integer array, including a readonly
`[Int]` view, and returns a value:

```sollang
1..100 -> fold 0 sum, i {
    sum + i
} -> total
```

Range inputs may be literals, named values, parameters, or function results.
The source is evaluated once before iteration. All forms consume the same
normalized inclusive pair of `Int` endpoints; a half-open range is normalized
when its value is created. Iteration stops at the final item even when that
endpoint is the maximum `Int`. Other concrete source types are rejected at the source
expression location before code generation.
A readonly range or integer-array reference is read as its canonical value
before folding. Its storage remains borrowed; this introduces no ownership
transfer or implicit collection clone. Direct range `each` likewise reads a
readonly `Range` reference before iteration.

The first expression after `fold` is the initial accumulator value. An empty
array or range returns that initial value without evaluating the body. The first
name is the accumulator binding inside the block and the second name is the
range item binding. The pair may be omitted, in which case the names are `acc`
and `it`. Both names belong only to this fold body. Commas in the initial
expression or body never declare role names. The block must return the next
accumulator value. The
current implementation supports integer accumulators and lowers the built-in
directly to LLVM loop blocks with accumulator and item phi values.

## Conditionals

The current conditional syntax is flow-oriented:

```sollang
condition -> if {
    thenBody
} else {
    elseBody
}
```

The expression on the left must be `Bool`. `if` may be used as a statement when
both branches produce `Unit`; in that form the `else` branch may be omitted. When
`if` is used as a value, `else` is required and both branches must produce the
same type.

For a failure-only guard, keep the positive validity condition and use
`unless`; it is equivalent to `not condition -> if { ... }` without adding a
negation wrapper around a long expression:

```sollang
decoded.nextOffset == UIntSize(bytes -> len) -> unless {
    Result<Message, Error>.Err(error(50)) -> return
}
```

```sollang
n == 9 -> if {
    "nine"
} else {
    "other"
} -> label
```

For multiple ordered conditions, `when` is preferred over chaining nested
`if`/`else` expressions. Sollang does not add a prefix-style `elsif condition`
after the flow-style `condition -> if`, because that would reverse the reading
direction inside one decision:

```sollang
when {
    score >= 90 { "A" }
    score >= 80 { "B" }
    score >= 70 { "C" }
    else { "F" }
} -> grade
```

`when` checks arms in order. Each arm condition must be `Bool`; the `else` block
is required in the current expression form; all branch values must have the same
type. When an integer-valued `if` or `when` appears in a typed context such as a
function argument, struct field, return value, or numeric operand, that expected
integer type is propagated through surrounding arithmetic and into every arm.
The existing type of a mutable rebind and the element/value type of an indexed
assignment are also typed contexts. Nested value-form `if` expressions in a
declared integer return preserve that return type during semantic analysis and
code generation.
Numeric literals therefore stay unannotated instead of requiring a redundant
constructor. Branch-local bindings do not escape their branch body.
A subject-style `when` that is the final value of a declared integer-returning
function inherits that declared result type for every integer-literal arm and
returns the selected arm value, never the subject. A nonterminal `when` cannot
replace a later function-body result.
Nested ordinary and subject-style `when` expressions forward their selected
values through a continuing arm when the enclosing expression needs that value.
Statement-position loop bodies do not consume their terminal expression value.
When every arm of a Boolean-condition or subject-style `when` returns, the
selection has no continuing result or merge edge. This termination also applies
when the selection is nested in another control region; enclosing branches
must not store a result or add a continuation edge for it.
This context includes the `else` arm and unary negative integer literals.
Literal range errors are rejected before IR generation. An independently typed
arm value retains its own type; the declared return context does not coerce it
to match a literal arm, and incompatible continuing arm types are diagnosed.
Only arms that reach the join contribute a terminal result value. A returned
match preserves each call's declared canonical type, including its generic
arguments; an earlier nested call is not the arm result. Result propagation
`?` produces the operand's success type and checks its error type against the
enclosing function, without replacing the operand's success type.
When every arm of a source-final `when` returns explicitly, the function body
terminates without a merge value or implicit return. The emitter identifies
conditional arms and `else` from their AST roles: a conditional arm tests its
body region for termination, while `else` tests the arm region itself. If a
later sibling follows the control, its continuation and fallback remain live.

When every arm compares the same value, the value can flow into `when` once and
each arm can start with a comparison operator:

```sollang
score -> when {
    >= 90 -> "A"
    >= 80 -> "B"
    >= 70 -> "C"
    else -> "F"
} -> grade
```

This form is equivalent to the full-condition form for ordered integer
comparisons, but the subject expression is evaluated once before the branch
chain, including when the `when` itself is part of a loop, branch, or
short-circuit condition. Every signed, unsigned, pointer-sized, and code-point integer subject is
supported. Numeric literal arm operands are contextually typed from the
subject; nonliteral operands must have the same integer type. The current
shorthand supports `==`, `!=`, `<`, `<=`, `>`, and `>=`.
It also supports inclusive range arms:

```sollang
score -> when {
    90..100 -> "A"
    80..89 -> "B"
    70..79 -> "C"
    else -> "F"
} -> grade
```

When a one-input function uses the default `it` input, the subject can be
omitted entirely:

```sollang
grade: Int -> Text => when {
    90..100 => "A"
    80..89 => "B"
    70..79 => "C"
    else => "F"
}
```

If the input is explicitly named, pass it explicitly into `when`:

```sollang
grade score: Int -> Text => score -> when {
    >= 90 => "A"
    >= 80 => "B"
    >= 70 => "C"
    else => "F"
}
```

## Value-Flow Calls

Sollang accepts `->` as the preferred direction for function calls where the
input value should be visually explicit:

```sollang
main {
    getName() => name
    7 -> square => num
    "Hello, $name. square = $num" -> print
}
```

The expression on the left flows into the function or callable path on the
right. `->` is a fluent pipeline step, not a binding form. The example above is
semantically equivalent to:

```sollang
print("Hello, $name. square = $num")
```

This makes argument flow and return flow visible without discarding normal
parenthesized calls where they supply arguments. Zero-input functions use
explicit call syntax such as `getName()`; the value-flow form is the preferred
Sollang style for single-primary-input operations.

Return values are bound with `=>`:

```sollang
getName() => name
7 -> square => num
name -> greeting => message
```

The `value -> tap target` form evaluates its side flow and yields the original
value. When a terminal tap of a named affine source is bound to a new name,
that binding takes the source's cleanup obligation and the former name is
consumed. A readonly side target borrows the source while it runs; the final
owner is dropped exactly once. A plain affine alias binding remains invalid.

Function targets in a value-flow statement should omit empty parentheses:

```sollang
7 -> square => num
"Hello, $name. square = $num" -> print
```

One-input flow targets omit empty parentheses because the flowed value is the
function input. A truly zero-input function uses call syntax (`nowMillis()`).
Flow targets
with additional arguments are supported for receiver-style
operations such as `values! -> push(10)` and `scores! -> put(3, 300)`. When a
function-like target receives a brace code block argument, the block argument is
the call marker: `1..9 -> each { ... }` and `1..9 -> each i { ... }` remain
valid without `each()`.

Sollang has only expression-first binding and assignment:

```sollang
num = square(7)
n * i => value
```

The corresponding function type notation follows the same direction:

```sollang
greeting: Text -> Text
print: Text -> Io<Unit>
stdout.write: Bytes -> Io<Int>
```

The current parser accepts:

```sollang
value -> function
```

as a `FlowExpression`. Since binding is now explicit with `=>`, a bare flow
target is never interpreted as a binding. Semantic analysis resolves each target
as a callable path. The executable lowering for unary calls remains equivalent to:

```sollang
function(value)
```

The callable path after `->` is authoritative independently of syntax in the
source expression. An opening parenthesis in an earlier direct call or enum
constructor does not bound qualified-target lookup. Thus
`frames.Value.Crypto(payload) -> frames.encodeValue?` resolves the qualified frame
codec even when the enclosing function is also named `encode`.

Chained value-flow calls are parsed left-to-right:

```sollang
text -> trim -> lower -> slugify => slug
```

A newline may appear before a continuing `->` or any binding/assignment `=>`,
including indexed and field targets.
Because neither token can begin an independent statement, the continuation is
unambiguous:

```sollang
text
    -> trim
    -> lower
    -> slugify
    => slug
```

Boolean composition may likewise continue with line-leading `and` and `or`:

```sollang
user.isActive
    and user.profile.isVerified
    and request.canWrite
    -> if {
        save
    }
```

The formatter indents continuation arrows and boolean operators one level
beyond the source line. A block opened by a continuation keeps that additional
indentation for its body and closing brace.
Boolean continuation keywords must end at an identifier boundary. A BMP
letter, decimal digit, or `_` immediately after `and` or `or` makes it part
of an identifier, so names such as `and漢字` and `or가` do not gain continuation
indentation.
It preserves the exact left-to-right evaluation order; the vertical form does
not create a different AST or an implicit scope.

Role-local names may be omitted when they are uniquely determined. Function
inputs and block items default to `it`. A fold with no explicit names defaults
its accumulator to `acc` and its item to `it`:

```sollang
1..100 -> fold 0 {
    acc + it
} => total
```

The explicit `fold 0 total, value { ... }` form remains available when domain
names communicate more meaning.

Initial constraints:

- The first supported argument is a displayable scalar expression.
- Plain and interpolated string literals are valid displayable expressions.
- Integer expressions are displayable through invariant decimal formatting.
- The output target is standard output.
- The emitted data is exactly the evaluated string content, with no implicit
  newline.
- Output failure must not be silently ignored.
- The exact user-facing error-handling syntax is still open.

## Cross-Platform Output Binding

Although `print` is simple at the surface, it is a platform-bound I/O primitive
inside the compiler and core library.

The compiler chooses the output backend from the target triple at compile time.
There must be no generic runtime dispatch layer for selecting the OS backend.
Small OS-required runtime checks are allowed inside a selected backend, such as
distinguishing a Windows console handle from redirected stdout.

### POSIX-like Targets

For Linux, initial lowering targets a minimal stdin/stdout path equivalent to:

```text
write(stdout_fd, ptr, len)
read(stdin_fd, ptr, len)
```

Requirements:

- Treat short writes as an output failure in the current runtime slice.
- Preserve buffered stdout flush failures, including the final process flush,
  in the process failure state. A later successful write or empty flush must
  not erase an earlier output failure. Apply this rule on Windows as well.
- Treat read failure, EOF, or invalid integer text as input failure.
- Avoid heap allocation for static string literals.
- Keep the ABI boundary explicit.
- Use `main` as the Linux executable entry point.

### Windows Targets

For Windows native targets, stdout must be Unicode-correct and efficient.

Requirements:

- If stdout is redirected to a pipe or file, write UTF-8 bytes directly.
- If stdout is a console, use a console-correct path such as UTF-16 output.
- For string literals, compile-time generation of UTF-16 companion data is
  preferred over runtime heap conversion.
- Handle partial writes and API failures explicitly.

Windows COM declarations accept standard GUID spellings `N`, `D`, `B`,
`P`, and `X` for both CLSIDs and IIDs. Equivalent spellings produce the
same Windows ABI bytes. Invalid GUID strings are diagnosed at the interface
declaration before native code generation.

Windows COM registered activation uses `CoCreateInstance` with class context
`23`; an explicit server selects its direct class-factory path instead.
Native linking includes optional Windows import libraries when the emitted LLVM
declarations require them, including `ole32` for COM initialization. Inspect the
complete LLVM file with bounded read storage, preserving matches across read
boundaries; declarations may follow emitted functions. A failed inspection is
a build error rather than evidence that optional imports are unnecessary.
Native Windows linking treats linker warnings as build errors. Merge unwind
metadata through `.rdata` into `.text` without a second `.xdata` merge.

`QueryInterface` returns `Ok` only when its `HRESULT` is nonnegative and its
output pointer is nonnull. Otherwise it returns `Err` with the original
`Int32` status, including zero when a server reports success without a value.
Only an accepted interface result acquires an owner; a rejected output is not
released by the compiler.

### WASI Targets

For WASI-style targets, initial lowering should use the target ABI's stdout
write primitive, such as `fd_write`.

Requirements:

- Preserve exact UTF-8 bytes.
- Avoid assuming a host OS console.
- Report unsupported capabilities at compile time where possible.

### Unsupported Targets

Unsupported output targets must fail at compile time with a clear diagnostic.
They must not silently fall back to another backend.

## LLVM Lowering Direction

Runtime helper bodies follow reachable functions and calls, including runtime
operations required by the transitive owned-type drop closure. An unused
standard-library declaration or semantic type alone does not require its
runtime helper bodies. Preserve ABI type definitions referenced by declared
struct layouts even when their operations are unreachable. Runtime declaration
diagnostics remain independent of helper selection, and every emitted call
must retain its matching declaration or definition in the LLVM module.

Internal function symbols must preserve canonical function identity, including
the distinction between namespace separators and identifier underscores.
Replacing both with the same character is not a valid encoding. Both
emitters retain simple ASCII qualified names and use a disjoint, complete
UTF-8 hex encoding for other canonical names. Native-library symbol names
remain governed by their explicit foreign-function declarations.

Function references use the canonical qualified function name, separately from
the declaration keys used by nominal type layouts. Both emitters prepare the
same `sollang_fn_` identity before LLVM quoting; local functions also retain
their lexical declaration suffix. Definitions, calls, runtime wrappers and
specialization base names consume that prepared identity. Physical source,
symbol, AST and token positions remain lookup coordinates rather than names
for non-local functions. SSA values, type layouts, private globals and
specialization arguments retain their independent naming rules.
Internal source-function definitions and calls pass the shared runtime context
as five opaque pointer arguments, in this order: `stdin`, `stdout`, `written`,
`read`, `ok_state`. Declared inputs follow that prefix. A call forwards its
caller's actual context; foreign ABI entry points retain their explicit ABI.
The emission inventory contains each canonical non-local function or generic
specialization once, even when distinct call-site type views resolve to the
same concrete identity. Lexical local functions retain their own instances.
Self-host specialization arguments use a complete ordered concrete type recipe
and the exact numeric generic value, with an explicit marker for absence.
Recipe dependencies follow ordered roots rather than source type-table slots;
ordered root references retain repeated arguments and the result-type boundary.
The template's complete declaration name remains the base. Definitions, async
definitions, direct calls and function values share one prepared suffix table.
Its owned storage backs borrowed name views for the emitter's lifetime.
Production nominal LLVM struct definitions and references use their complete
declaration key as well. A source module/symbol pair only indexes that table.
The context-free type-metadata inspection API retains its coordinate display;
production fallback emission uses the context-aware writer instead.
SSA value and label ordinals are local to the emitted function partition.
Program-wide auxiliary symbols use a separate naming domain; resetting local
counters must not merge string literals, static storage or callback symbols.
String literal globals retain a complete lexical declaration scope and a local
literal ordinal. Physical source/token positions only locate that scope and
ordinal. Inlined and generic copies of the same immutable lexical literal share
one definition; the emitter owns the encoded name storage for all borrowed views.

Checked compilation admits syntax and library declarations before semantic
lowering. A rejected function signature stops before call-context resolution
and typed-IR construction: invalid mutable input storage and unused generic
input parameters keep their declaration diagnostic ahead of body errors.
The rejected result retains its source snapshot for the same module name,
source position, and message used by ordinary semantic diagnostics. It does
not construct a partial emitter context. An admitted result carries the full
emitter context and follows the existing semantic, IR-invariant, and target
checks. Diagnostic-only validation returns the semantic count without emitting
LLVM or diagnostic stdout, including when rejection occurs before typed IR.

For the current runtime sample:

```sollang
getName: -> Text {
    "dimohy"
}

square: Int -> Int {
    it * it
}

main {
    getName() => name
    7 -> square => num
    "Hello, $name. square = $num" -> print
}
```

The intended lowering shape is:

```text
static global utf8 bytes: "dimohy"
function getName -> returns text slice
function square -> accepts i64 %it, evaluates %it * %it at runtime, returns i64
runtime decimal conversion helper for integer output
native entry function
-> call getName() as a zero-input invocation and bind name to returned text slice
-> pass 7 to square through flow and bind num to returned integer
-> write string literal segments directly
-> write name as a text slice
-> convert num to decimal bytes at runtime and write them
-> resolve print as global alias for the Sollang function sys.io.print
-> inline sys.io.print to sys.runtime.print
-> lower sys.runtime.print to selected backend output bytes
-> return process exit code
```

Optimization requirements:

- String literals are emitted as immutable globals.
- `(ptr, len)` should be passed without copying.
- Interpolated strings should avoid heap allocation when all parts are known
  static strings.
- Runtime function calls are emitted even when the current implementation could
  theoretically constant-fold the sample.
- Printing segmented string parts directly is preferred over building a
  temporary heap string.
- Platform output calls should be direct and inlinable when practical.
- The final executable should be produced through LLVM's native target pipeline.

## Implemented Language Surface

The current compiler supports:

```sollang
getName: -> Text {
    "dimohy"
}

square: Int -> Int {
    it * it
}

main {
    getName() => name
    7 -> square => num
    "Hello, $name. square = $num" -> print
}
```

and the cumulative input and loop sample shown above.

Current backend:

- targets: Windows x64, Linux x64, and browser WebAssembly
- x64 native CPU dispatch records a process-stable mask from the supported
  CPUID leaves. AVX, AVX2, VAES, and VPCLMULQDQ require OSXSAVE and both XMM
  and YMM state in XCR0. The AES-128, GHASH, and SHA-256 resolvers share this cached
  mask. GHASH selects carry-less multiplication only when SSE2, AES, and
  PCLMULQDQ are usable. Otherwise, it uses the portable field multiplication
  with the same block format and authentication result. SHA-256 uses the
  SHA instructions with SSE2 when available. Both SHA-256 paths consume the
  same round constants and 64-byte blocks and update the same eight state
  words. Buffering and padding use the common Hasher implementation.
  Browser output stays on the baseline and does not emit the x64 detector.
- LLVM toolchain: LLVM 22.1.8, downloaded under `.tools` by `scripts/sollang.ps1`
- lexer: generated from `syntax/sollang.lexer` by a Roslyn incremental source
  generator
- parser: generated from `syntax/sollang.grammar` by a Roslyn incremental source
  generator
- generated grammar rule identities follow declaration order. Append new rules
  after existing declarations to keep their numeric identities stable. Changing
  an existing identity requires an explicitly approved, versioned parser ABI
  migration.
- semantics: zero-argument and one-input function declarations, including
  default `it` inputs, explicit input names, local function scopes, standard
  library loading, global aliases for `sys.io`, built-in block-function calls,
  string, integer, and boolean bindings, checked integer `+`, `-`, `*`, `/`,
  `%`, unary `-`, parenthesized expressions, integer comparisons, short-circuit
  logical expressions, scalar interpolation, flow-oriented `if`,
  full-condition `when`, subject-value `when`, range-arm `when`, `fold`, `Int`
  static arrays, `Int` dynamic arrays, `{Int: Int}` dictionaries, checked
  indexing, mutable container bindings, move-consuming owner-returning container
  transforms, nominal inline `struct` values, complete field initialization,
  direct nested field access, readonly `self` methods in `impl` blocks,
  parenthesis-free computed members, payload `enum` values, exhaustive enum
  `when` patterns, nominal traits with explicit implementations, explicit
  affine `dyn<Trait>` conversion and vtable dispatch, checked
  one- and two-type generics with trait bounds, associated-type inference, and
  monomorphization, compile-time
  `Int` value generics with explicit fluent specialization such as
  `value -> fill[4]`, trait associated types with static `impl` bindings and
  trailing constraints such as `where T: Source, T.Item == Item`, receiver-argument
  flow targets, explicit `box T` owners, recursively sized user types through
  boxed fields or enum payloads, readonly owned-value borrows, static recursive
  drop glue, and expression-first bindings are type-checked
- fixed array literals preserve homogeneous element type for `Int` and `Text`;
  `Text` arrays use 16-byte `%sollang.text` elements, checked indexing returns
  `Text`, and their backing storage is deterministically released
- copyable user `struct` and `enum` elements receive an element-specific
  parametric array type and use their exact LLVM aggregate layout; arrays of
  recursively owned elements call static element drop glue for every initialized
  slot before freeing the backing buffer; an owned indexed element can be
  borrowed only as a direct readonly-call argument, while `take` transfers one
  slot without leaving a second owner
- growable arrays preserve `Text` and user-value element layouts, support typed
  empty capacity hints, checked indexing, `len`/`capacity`, type-checked mutable
  `push`, aggregate-aware growth copying, and runtime-length recursive drop
- growable arrays may own growable array elements such as `[[Int; ~]; ~]`;
  each element uses the growable owner's pointer/length/capacity descriptor,
  ownership transfers on insertion, and recursive drop releases inner storage
  before the outer buffer. A readonly borrow of an owned array cannot be copied
  into that owning storage.
- an owning local struct-literal binding applies the same borrowed-source
  check before acquiring cleanup responsibility. A readonly array input cannot
  initialize an owned field in that local aggregate. Move inputs and independent
  fixed-storage value copies retain their existing transfer and copy rules.
- a borrowed parameter that transitively owns storage cannot be embedded in an
  owned function result; ownership must be transferred with `move`, or the API
  must return a borrow or an explicit copy. This is a compile-time error with a
  source-level repair hint in both managed and self-host compilers; checked
  self-host emission stops before LLVM output
- value-flow calls: `value -> function` and compatibility spelling
  `value -> function()` are parsed as a flow AST and lowered by
  semantic/codegen stages according to target position; bare flow targets cannot
  introduce bindings
- input: `sys.io.readInt` and alias `readInt` lower to a selected stdin backend
  primitive and return an integer value
- file/random workflow: `seedRandom` initializes a deterministic LCG state,
  `randomBelow` returns a pseudo-random integer in `0..maxExclusive-1`,
  `openIntWriter`/`writeInt`/`closeIntWriter` write buffered binary `Int`
  records, and `openIntReader`/`closestInt`/`closeIntReader` query sorted binary
  `Int` records
- loops: `start..end -> each i { ... }` and `start..end -> each { ... }` are
  modeled as block-function calls and lower directly to LLVM basic blocks with
  an SSA phi value for the loop variable, without runtime closure allocation or
  dynamic block dispatch
- folds: `start..end -> fold initial acc, item { nextAcc }` lowers directly to
  LLVM basic blocks with SSA phi values for the item and accumulator, and returns
  the final accumulator value without runtime closure allocation or dynamic
  block dispatch
- IR output: immutable UTF-8 literal segments, runtime function calls, runtime
  i64 arithmetic/comparison, i1 boolean values, one-evaluated subject values for
  subject-value `when`, branch/phi conditional lowering, named inline LLVM
  aggregates for user structs, statically dispatched methods, inlined local
  functions, and runtime integer decimal output
- incremental LLVM units: the production emitter writes one target/configuration
  prefix, stable-hash-ordered per-module function units, and one program suffix.
  Unit-local string symbols and function-local SSA numbering make module text
  independent of earlier emission order. `sollang build` may reuse a module only
  when its exact implementation, transitive public interfaces, concrete
  specialization inventory, compiler identity, target, and configuration match.
  The persistent binary generation has bounded lengths, canonical unit order,
  full module identities, the schema-1 per-fragment and envelope checksums, and is
  atomically replaced only after a successful link. A corrupt or incompatible
  generation is reported and rebuilt; cached and clean LLVM bytes must match.
  Module identities require strict UTF-8 and at most 1,048,576 encoded bytes.
  The global module may retain its empty identity. Equal stable hashes are ordered by
  their complete identities using ordinal UTF-16 order; a hash tie alone is
  not a duplicate. An exact duplicate identity or a forged identity hash is
  rejected. Each LLVM fragment also requires strict UTF-8 after checksum and
  padding validation, including scalars split across packed-word boundaries.
  Empty fragments remain valid; malformed text is rejected before decoding or
  merging a generation.
- shared codegen key rules: domain tags and ordered input-part sequences come
  from compiled C# `CodegenKeyRule` values. Generated SLG retains the typed part
  schema and ordinal mapping. Hashing preserves each supplied field sequence,
  UTF-8 byte length and bytes, field delimiter, shared seed and fingerprint
  equation. Numeric fields use invariant lowercase hexadecimal with exactly
  sixteen digits. A requested input must be present exactly once; an empty
  sequence is distinct from a missing input. Layout generation does not replace
  discovery of current source, interface, dependency, type-universe and emission
  facts or prove production cache consumption.
  Bounded-array and bounded-dictionary layout records include capacity alongside
  element or entry layout facts. Prepared type identities reuse equal storage
  shapes including capacity. A new bounded dictionary first interns its heap
  dictionary layout, preserving the C# type allocation order.
  The current shared type-universe plan has no standalone `BitSet<N>` layout
  record. A registered BitSet retains its bit count in its resolved type name
  and module/function identity. Its positive bit count, known inline size and
  eight-byte alignment must be valid before applying the plan's category selection.
  Ordered synthetic type registration still interns each concrete BitSet by its
  positive bit count. BitSet recipes have no element dependency; repeated counts
  reuse the same identity, and a readonly reference registers its BitSet target
  before the reference identity. Declaration and resolved-use registration must
  preserve these identities independently of the type-universe category plan.
  `Set<T>`, `Deque<T>` and `BinaryHeap<T>` retain distinct factory identities
  when ordered synthetic types are registered. Set cache records use dictionary
  storage with a `Unit` value, zero value size and alignment one. Deque and heap
  records use dynamic-array storage. Concrete and abstract signature records
  consume the same semantic storage-family classification and layout rules;
  the source collection name does not become an unresolved nominal type.
  Public struct, enum, trait and function interface fields use these same
  compiled rules. Current declaration adapters supply complete declaration names,
  parser type spelling, visibility, ordered members and signature facts; the
  generated layouts select their order without embedding another SLG field
  sequence. Private bodies and comments do not enter these public interface
  fields. Live declaration discovery and complete module-interface hashing
  remain required independently of layout generation.
  Eager function-signature type binding uses one compiled C# policy for return
  annotations, explicit ownership annotations, callback results and parallel-role
  names. Generated SLG consumes those decisions. Abstract metadata signature
  identities retain generic parameter roles separately from concrete runtime
  types; selecting such identities does not supply metadata names or layouts.
  The metadata provider projects selected abstract signatures through the same
  display-name rules and aggregate layout refinement as concrete declarations.
  Generic role sizes come from the compiled binding policy. Abstract descriptors
  and shared role aliases occupy a separate identity space beyond the runtime
  arena; their field and payload identities remain linked to the actual types.
  They contribute metadata without making an open type a concrete runtime value.
  Codegen requests compose current source-module interfaces, source implementation
  hashes, ambient standard-library interfaces, complete type metadata, emission
  identities and transitive dependency interfaces through the compiled key rules.
  An emission module without a source entry receives the synthetic interface and
  implementation rules. Whole implementation keys retain stable-hash/full-name
  ordering across both source and synthetic entries. Prefix and suffix keys use
  their distinct rules. Emission facts are explicit inputs; source text does not
  replace unavailable function identities, and request construction alone does
  not establish cache lookup, fragment consumption or publication.
  Stable semantic type identities use the compiled constructor spellings in both
  the C# encoder/parser and SLG projection. They retain nominal struct/enum
  identity, builtin enum spelling, exact product labels and recursively encoded
  element types. Runtime Result aliases follow the compiled alias-name catalog
  and their actual Ok/Err payload annotations.
  Structural product interning uses ordered field types and exact labels across
  declaration-chain and field-registry representations. Repeated specialization
  reuses the existing concrete identity independently of construction order.
  A field-metadata projection may expose that identity's existing declaration
  edges, but must not change its chain, existing fields, or source identities.
  Specialization must not publish an unused duplicate product as an intermediate.
  Label and function-frame lengths
  count UTF-16 code units even though stored field bytes are UTF-8. Display names
  and arena coordinates do not replace these structural identities.
  Bound function identity framing follows the compiled header and tail part
  plans shared by C# and SLG. The header contains the complete fixed signature
  facts; the tail retains COM metadata, ordered additional parameters and block
  parameters, ordinal associated types and ordinal effects. These streams have
  no hash-domain prefix. Ordinary explicit declarations and concrete impl methods
  derive their name, owner, resolved types, ownership and effects from current
  preparation, rather than accepting an externally supplied C# function string.
  Resolved ordinary functions, including omitted input or return annotations,
  consume their concrete parameter and result types from the same typed function
  facts used by emission. Source inference markers do not replace bound types
  in the identity. Ordinary and specialized bindings use one signature model;
  only a specialization adds its ordered argument identities to the name.
  The type nodes, references and ordered field facts belong to one resolved
  type graph. Declaration fields must not be combined with later type nodes.
  Concrete function specializations derive their ordered argument environment
  from the actual typed call plan. Their identity retains the template's generic
  names and type syntax while replacing bound input, return and additional
  parameter types and recording concrete specialization types. Generated names
  use the registered semantic argument identities, never IR offsets or ABI names.
  Local function identities retain their complete source name, including an
  explicitly written qualified path, use the local
  scope marker and embed the complete identity of their containing function.
  Nested parents are captured before children; identical local names under
  different parents remain distinct. Inferred local signatures use the same
  resolved parameter and result facts as ordinary function emission.
  The default native-symbol metadata retains the declaration's last name
  segment, independently of its qualified source name and lexical parent.
  Integer value specializations retain the compiled `$v<value>` name component
  and optional `$t<element-id>` component, and encode the integer separately in
  the shared specialized-value field. Missing secondary or tertiary type slots
  remain absent. Compiler-only constant parameters do not become additional
  runtime parameters; concretized additional parameters have no deferred template.
  User stream signatures retain Unit as the return type and separately encode
  their element type and generic stream template. Implementation method identities
  include associated names in ordinal order and their resolved stable types.
  Module emission fingerprints select User functions from the bound function
  dictionary and order their identities by function name with ordinal comparison.
  Global alias entries retain dictionary multiplicity in this field stream even
  though stable function identity indexing records the target function once.
  Concrete type uses extend the declaration registry in semantic binding order.
  Standard library sources use ordinal UTF-16 relative-path order before binding.
  Array receiver lookup records its readonly slice owner after the receiver and
  before additional arguments; async calls record the corresponding Task type.
  Integer value generic calls specialize signature types with their actual value
  through the same typed specialization rules used by function lowering.
  Ordered product field recipes preserve exact labels and field types without
  allocating reference TypeIds for their internal field-list nodes.
  A repeated concrete call contributes the same function identity once.
  Generic declaration identities retain their ordered parameter names, trait
  bound and associated-type equality facts. A deferred composite input has no
  bound input type, whereas a deferred composite result or additional parameter
  retains Unit plus its exact type template. These decisions follow the shared
  function binding policy; template syntax never substitutes for a runtime layout.
  Missing collectors for other binding modes remain incomplete cache integration;
  source hashes and ABI-scoped names must never substitute for those facts.
  Parser builtin type-name classification uses one compiled C# catalog shared
  with parser source generation and the generated SLG policy. This classification
  preserves parser spelling and qualification decisions; it is distinct from
  semantic builtin numeric identities. Text policy export accepts only static,
  zero-input methods whose compiled body is a literal `ldstr` followed by `ret`,
  with printable ASCII content of at most 4096 characters. Unsupported bodies,
  control characters and non-ASCII literals are rejected before source generation.
  A build checks generated-policy consistency for roots owning the compiler
  project or a policy's C# source, and for inputs claiming generated provenance
  through a generated header or region marker. A path shared with an ordinary
  authored module does not establish policy ownership. Removing a marker from
  an owned output does not disable validation. Explicit policy synchronization
  continues to require the complete source authority.
  Source type fields retain the parser's canonical type spelling: punctuation
  spacing, normalized decimal extents, product labels, imported paths and current
  generic or associated names. Open imports respect declarations in every file of
  the current logical namespace; ambiguous candidates cannot supply a type field.
  The source package retains its owners while returned field bytes are owned.
  Type-field projection alone does not establish complete declaration projection
  or module-interface cache admission.
  Public struct and enum declaration facts retain complete containing names,
  every struct field irrespective of member visibility, source member order,
  and an empty payload field for payload-free variants. Fact adapters bind
  generated rule parts; unsupported declaration categories must fail explicitly
  rather than masquerade as a complete module interface.
  Trait facts retain associated-type and method source order. A method records
  its name, self ownership, return type, additional parameter count, and each
  additional parameter's type and ownership. Synthetic self symbols do not enter
  that count. Empty traits still bind the required empty groups; parameter names
  do not enter the trait method interface. Numeric metadata uses invariant decimal
  spelling, with Default, Move and MutableBorrow represented by 0, 1 and 2.
  Inner named-type pairs, owned-type pairs, named owned parameters and trait
  method records also consume compiled shared field-order plans. Their rule
  labels are diagnostic metadata: only outer interface records serialize a
  domain field. Changes to inner plan order flow through policy generation and
  both fact providers; unavailable requested facts fail explicitly.
  Function source facts distinguish input and declared result annotations,
  no-input declarations, low-bit input ownership, async state and stream element
  metadata. Stream declarations contribute Unit as their interface return type.
  Effects are read from the signature clause and sorted ordinal UTF-16 without
  examining body text. Synthetic input aliases do not become additional
  parameters. Legacy generic slots retain the first three source generic names.
  Those compatibility slots do not limit declaration or specialization arity;
  resolved bindings and additional parameter fields retain every parameter.
  Generic type identities preserve the named enum spellings for the first three
  parameters and the decimal builtin identity for later unnamed enum values,
  consistently with the C# type identity and display-name rules.
  FunctionBlockFields and FunctionGenericFields are generated nested part-order
  rules. They contribute their selected fields without a nested domain label;
  changing part order changes the projection in both compilers, while changing
  only a diagnostic rule label leaves the field stream unchanged. A rule that
  requests an unavailable fact is rejected rather than silently shortened.
  Inferred signatures retain the shared managed inference marker before semantic
  result inference. Qualified ordinary function paths remain absolute. Constraint
  metadata retains the primary generic's first trait bound and last associated
  equality with canonical import/type spelling. Impl method identities compose
  trait, qualified owner and member; self input/result spelling uses the actual
  owner type, while methods without self preserve their explicit or absent input.
  Impl associated-type maps sort ordinal UTF-16. Native alias identities retain
  alias.member, and status/out interface results wrap the declared success type
  as Result<success, Int32>. Native headers accept optional try, then optional
  public, then the actual name; neither modifier creates an input binding.
  A logical module orders its sources by ordinal UTF-16 path. Within each
  source, the generated InterfaceDeclarations plan selects declaration
  categories, and each category is stably sorted by its full declaration name.
  The module hashes one continuous field stream containing each declaration's
  rule domain and fields. It adds no module domain or intermediate declaration
  hash. An empty public interface retains the shared checksum seed.
  An unfinished source projection must reject cache admission until its actual
  managed facts are available; that rejection does not remove supported language
  forms from the compiler parity and final verification requirements.
- module source key inputs group every file by its complete parsed namespace.
  Files use ordinal UTF-16 path order, matching exact-source semantic generations;
  case-distinct paths do not retain an input-order tie. The implementation hash
  includes each original UTF-8 source byte sequence, including comments, with its
  own length and delimiter. Paths determine field order but are not hashed as
  source content. Standard-library classification requires every member to be a
  standard-library source.
- process-backed self-host LLVM output preserves these same unit boundaries in
  comments. A checked native emission with a cache request starts with
  `; sollang.codegen.unit 0:`, writes each module after
  `; sollang.codegen.unit 1:<complete namespace>`, starts the suffix with
  `; sollang.codegen.unit 2:`, and ends with `; sollang.codegen.end`.
  Header lines end in LF or CRLF; fragment bytes retain their original spelling.
  A keyed unit places `; sollang.codegen.key <interface>:<implementation>`
  immediately after its unit header. Hashes are canonical unsigned decimal
  UInt64 values. Every unit in a keyed stream has exactly one key; a stream
  cannot mix keyed and unkeyed units. Legacy unkeyed streams remain readable.
  A reused unit places `; sollang.codegen.reused` immediately after its key.
  This marker is unique and is excluded from the cached fragment bytes.
  The CLI transport may precede the stream with one `; sollang workers = N`
  line, where N is a canonical positive Int. Transport consumers remove this
  invocation metadata before validating or publishing units; the strict unit
  reader still rejects text before the first unit header.
  The reader rejects malformed, overflowing, duplicated or misplaced keys and
  excludes key comments from borrowed fragment views. Module implementation
  keys also include the stable identities of the functions actually emitted,
  in ordinal order, using the generated C# emission-set arithmetic policy.
  Identity lengths and byte mixing use UTF-8 bytes, independently of the UTF-16
  field framing inside stable identities.
  The prefix and suffix have empty identities. Module identities obey the
  canonical UTF-8, size, hash and ordinal ordering rules above, including the
  valid empty global identity. The reader rejects missing or repeated boundaries,
  duplicate or unordered modules, truncation, and bytes after the final boundary
  before the native driver invokes the linker. The complete stream owner remains
  alive while fragment views are used. Reuse admission still requires the current
  implementation and dependency keys, and persistence requires a successful link.
  Before replacing a native codegen cache, the publisher verifies that the
  flushed temporary file contains the same bytes as the validated envelope.
  A framing, checksum or byte mismatch prevents replacement.
- canonical self-host module interfaces retain the full parsed namespace as
  length-prefixed UTF-8 bytes in the schema-2 interface payload. Whitespace and
  comments do not participate in namespace identity. The namespace hash is a
  lookup accelerator; equality requires the complete canonical word sequence,
  including the namespace and exported signatures. Older interface payloads
  are incompatible and must miss reuse. Record selection must continue through
  a hash collision bucket. Imports resolve by the complete parsed namespace;
  dependency reuse also compares the target's full cached canonical interface.
  An unchanged public interface may preserve consumers after a body-only edit.
- complete typed-IR artifacts retain the exact owning source bytes in a
  bounded, checksummed identity envelope. Canonical module ordinals replace
  namespace hashes inside the structural payload, and decoding maps those
  ordinals back to current source indexes only after exact source comparison.
  Source order does not affect the artifact. A changed or missing source
  invalidates complete-IR restoration because its syntax and symbol ordinals
  are source-local. This exact artifact contract does not authorize skipping
  changed-source semantic validation or replace semantic owner restoration.
  The producer retains the final resolved call context and its inferred type
  table together. Encoding reports an explicit failure and publishes no payload
  when an IR type reference is outside that table or structural type validation
  fails; an invalid reference must never become an absent type. Decoding must
  preserve every typed node, although canonical type IDs may be renumbered.
- exact-input frontend cache: after a successful link, `sollang build` records
  the exact root, manifest, standard-library, and discovered user-source bytes in
  a checksummed snapshot bound to the SHA-256 digest of the matching LLVM-unit
  generation. If compiler, target, configuration, source sets, bytes, snapshot
  checksum, codegen digest, and codegen envelope all match, a warm build skips
  lexing, parsing, semantic analysis, and LLVM emission and links the validated
  units directly. Any source change falls back to the normal frontend and may
  still reuse independently valid LLVM units. Snapshot comparison is streamed;
  publication uses a same-directory write-through temporary file and atomic
  replacement after a successful link.
- semantic owner restoration retains a static-array allocation plan alongside
  owner facts. Only arrays with a fully concrete element graph enter this plan.
  Associated-type annotations in trait prototypes remain deferred until
  implementation substitution; a resolved outer wrapper does not make an
  unresolved nested element concrete. Declaration fingerprints, plan capture
  and restoration share the same recursive concreteness decision. Admitted
  element recipes retain all identity and slot-conflict checks.
  Before restoring owners, it validates compiler, target,
  configuration and the current declaration fingerprint, resolves each saved
  element recipe, and reserves array slots in saved ID order. A saved slot is
  an allocation coordinate, never a replacement for structural type identity.
  Other types use the first unreserved vacant slot before extending the table.
  A reservation may reuse an already occupied slot only when that slot is a
  resolved array with the same element and length. A conflicting occupied slot
  or an identical shape registered at another ID rejects the saved plan; a
  failed reservation must not be reported as a successful restoration.
  Restoration is transactional; rejected metadata leaves the current table
  unchanged. The SLG owner container writes version 2 with this plan and still
  reads version 1. The plan accepts at most one million saved type slots,
  matching the managed semantic cache's record bound.
  Inferred product fields serialize from the ordered semantic field arena;
  signature products additionally validate their canonical field terms.
  Both retain exact label bytes, label presence, field order and field types.
- code-generation signature registration includes named boxes, dictionaries
  and dynamic traits. Box identities consume the existing named-box catalog
  and generated primitive-name policy in declaration registration order;
  dictionaries intern both resolved component identities, including the
  predeclared `Int`/`Int` shape. Dynamic traits intern resolved declaration
  identities, so aliases share an identity and names in distinct modules do
  not collide. Registration errors are not successful cache admission.
- explicit-source, project and workspace builds use the same cache-aware
  native compilation and publication path. Manifest loading retains graph
  resolution, dependency locks and target filtering; its path adapter only
  supplies source text views to the common build. Output locking, compiler
  invocation, linking and cache publication do not have a second executable
  implementation for manifest inputs.
  Cached LLVM uses its producer's type coordinates. The compiler identity
  envelope prevents another compiler product from consuming those fragments.
  Cross-implementation verification resolves internal coordinates through
  complete declarations, structural layouts and alias multiplicity; internal
  numeric equality is not a language-level requirement.
- exact-product cache: a small checksummed `.product` generation binds the
  validated source snapshot, LLVM-unit generation, and final target artifact by
  SHA-256 together with compiler, target, and configuration identity. If all
  three files still match, an exact warm build also skips the linker. A missing
  or changed final artifact relinks from the already validated LLVM units and
  atomically publishes a repaired product generation without rerunning the
  frontend.
- semantic identity generation: a schema-9 `.semantic` generation stores
  canonical structural identities for bound functions and resolved generic call
  sites, the visible declaration-universe fingerprint, exact per-module source
  digests, and reusable function binding/captured-binding type maps.
  It never persists process-local `TypeId` values or AST object addresses, is
  bound to compiler/target/configuration identity, uses strict UTF-8 and bounded
  canonically ordered records, and protects the complete payload with SHA-256.
  After declarations are rebuilt, a changed-source build may skip body
  validation only when the function's module digest and the complete visible
  declaration fingerprint are unchanged. Persisted structural types are
  re-interned into the fresh type table. A parent and all recursively nested
  local functions are restored as one atomic tree. Stable syntax-call identities
  are assigned before resolution across ordinary calls, type applications,
  fluent targets, and block-function calls. Resolved edges carry either a
  generic template plus structural type/value arguments or the concrete
  signature of a synthesized runtime specialization. Rehydration reconstructs
  the current-session target, verifies its full stable identity, follows nested
  specialization edges, and restores user-specialization bindings. Main uses
  the same process when its executable module is exact. Function and main call
  restoration is transactional; any missing or invalid node, recipe, type, or
  target falls back to normal validation without publishing partial state.
  Publication is write-through and atomic after a successful link.
- self-host module-cache admission: `module_cache.preflight` validates the
  complete cache envelope and record structure before looking up a module or
  reading its source hash. A truncated, corrupt, or incompatible cache returns
  `false` without accessing an unvalidated record. A valid cache still requires
  the requested module identity and exact source hash.
- typed artifact decoding: validate the declared structural type count against
  the available record payload before allocating per-record decoder state.
  A rejected count returns its existing failure status with empty decoded
  tables; it must not allocate storage proportional to that rejected count.
- semantic type-term substitution: replacing a parameter uses the original
  replacement tree without substituting inside that tree again. Identity and
  self-containing replacements remain valid, including canonical aliases.
  Child indices are checked before traversal; invalid indices return status 1,
  while unresolved or cyclic arenas return status 2.
- common emitter: `LlvmEmitter` owns function calls, bindings,
  interpolation, local-function inlining, `each` lowering, integer decimal
  output, containers, and `readInt` parsing. It is split into partial files by
  lowering area so target-independent LLVM emission stays navigable.
- platform runtime layer: `LlvmRuntimePlatform` owns the target triple, native
  entry point name, external OS declarations, stdin/stdout handle setup, and
  byte-level `sollang_write`/`sollang_read_stdin` primitives
- Windows executable entry point: `sollang_process_start` calls the Sollang
  startup function `sollang_start` and passes its return status to `ExitProcess`.
- Windows imports: `GetStdHandle`, `ReadFile`, `WriteFile`
- Windows linker: `lld-link`
- Windows CRT: none
- Linux entry point: `main`
- Linux imports: `read`, `write`
- Linux linker: WSL `cc` after producing an ELF object with Windows LLVM `clang`
- executable size is toolchain, optimization-level, and feature dependent;
  dated measurements belong in `benchmarks/`, not in the normative language
  contract

The current runtime backend keeps source-language lowering shared across
targets. It calls generated user Sollang functions, inlines standard library
`sys.io` wrappers, converts integer output to decimal bytes at runtime, and
parses `readInt` in common LLVM IR. Only target triple selection, native entry
point setup, external OS declarations, byte writes, byte reads, and linker choice
are platform-specific.

## Current Module Layout

The compiler implementation is organized by responsibility:

- `Cli`: command line parsing and build orchestration
- `Lexing`: token model and generated lexer
- `Parsing`: parser helpers; the token-to-AST parser is generated
- `Syntax`: AST node definitions
- `Semantics`: current binding/interpolation/I/O/loop lowering
- `CodeGen`: shared LLVM IR generation plus target runtime platform layers
- `Tooling`: LLVM, Windows linker, and WSL Linux linker integration
- `stdlib/sys`: system-effect modules such as console/standard-stream I/O,
  process, and file, plus runtime ABI fragments under `stdlib/sys/runtime/**`
- `stdlib/std`: portable value and algorithm modules, including in-memory
  Reader/Writer implementations under `std.io`
- `tests/Sollang.ExampleTests`: executable sample expected stdout runner
- `selfhost`: Sollang lexer/parser/CST/AST, semantics, typed IR, ownership,
  incremental cache, LLVM emission, and native compiler driver modules

Lexer rules are expressed in the compact `syntax/sollang.lexer` file. The source
generator reads that file as an MSBuild `AdditionalFiles` input and emits
`TokenKind` plus the deterministic lexer during C# compilation.

Parser rules are expressed in the compact `syntax/sollang.grammar` file. The
source generator emits the C# bootstrap parser, while the generated ordinary
Sollang table drives the self-host lexer/parser/CST/AST pipeline. Byte-for-byte
table determinism prevents the two paths from silently drifting.

## Follow-On Design Extensions

The core syntax, ownership model, target matrix, compiler pipeline, and
self-hosting boundary are implemented. Possible future specifications must be
accepted explicitly and include their own executable evidence. Current
extension areas include richer format-specific serialization/decoding,
publishing/signing services, additional editor refactorings, and wider browser
host capabilities. None of these imply a fallback or weaken the existing
Windows/Linux/native ownership guarantees.
