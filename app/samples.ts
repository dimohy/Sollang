import type { Locale } from "./i18n";

type Category = "basics" | "flow" | "control" | "containers" | "types" | "advanced" | "streams" | "junctions";

export type Sample = {
  id: string;
  title: string;
  category: string;
  kicker: string;
  description: string;
  code: string;
  input: string;
};

type SampleDefinition = Omit<Sample, "category" | "kicker" | "description"> & {
  category: Category;
};

const definitions: SampleDefinition[] = [
  {
    id: "hello",
    title: "Hello and interpolation",
    category: "basics",
    input: "",
    code: `# Comments begin with a hash.
main {
    "Sollang" => language
    "Hello from $language!" -> println
    "Values flow from left to right." -> println
}`
  },
  {
    id: "main-block",
    title: "Declarations and main",
    category: "basics",
    input: "",
    code: `getName: -> Text {
    "Sollang"
}

square number: Int -> Int {
    number * number
}

main {
    getName() => name
    7 -> square => result
    "$name says square = $result" -> println
}`
  },
  {
    id: "flow",
    title: "Flow-first functions",
    category: "flow",
    input: "",
    code: `square value: Int -> Int => value * value

addTax price: Int, percent: Int -> Int {
    price + (price * percent / 100)
}

main {
    12
        -> square
        -> addTax(10)
        => total

    "Result = $total" -> println
}`
  },
  {
    id: "local-functions",
    title: "Local functions",
    category: "flow",
    input: "",
    code: `scale number: Int -> Int {
    double value: Int -> Int {
        value * 2
    }

    addBase value: Int -> Int {
        value + number
    }

    number -> double -> addBase
}

main {
    7 -> scale => result
    "Local function result = $result" -> println
}`
  },
  {
    id: "arithmetic",
    title: "Expressions and logic",
    category: "basics",
    input: "",
    code: `# Parentheses and arithmetic operators are expressions.
main {
    (7 + 5) * 2 => scaled
    scaled - 4 => adjusted
    adjusted / 5 => divided
    adjusted % 5 => remainder

    not (divided < 4 or remainder != 0) -> if {
        "Arithmetic is correct." -> println
    } else {
        "Arithmetic failed." -> println
    }
}`
  },
  {
    id: "input",
    title: "Standard input",
    category: "basics",
    input: "12\n30",
    code: `main {
    "First number: " -> readInt => left
    "Second number: " -> readInt => right
    left + right => total
    "Sum = $total" -> println
}`
  },
  {
    id: "loop",
    title: "Mutable while",
    category: "control",
    input: "",
    code: `main {
    0 => current!
    1 => next!
    0 => count!

    count! < 8 -> while {
        "fib = $(current!)" -> println
        current! + next! => sum
        next! => current!
        sum => next!
        count! + 1 => count!
    }
}`
  },
  {
    id: "when",
    title: "Subject and range when",
    category: "control",
    input: "",
    code: `main {
    85 => score
    when {
        score >= 90 { "Grade A" -> println }
        score >= 80 { "Grade B" -> println }
        score >= 70 { "Grade C" -> println }
        else { "Grade F" -> println }
    }
    "when completed" -> println
}`
  },
  {
    id: "each-repeat",
    title: "Range each",
    category: "control",
    input: "",
    code: `main {
    1..3 -> each {
        "Range item" -> println
    }
}`
  },
  {
    id: "custom-block",
    title: "Custom block and yield",
    category: "control",
    input: "",
    code: `notify value: Int -> Unit block item: Int {
    value -> yield
}

main {
    42 -> notify item {
        "notify invoked its user block" -> println
    }
}`
  },
  {
    id: "fold",
    title: "Range fold",
    category: "control",
    input: "",
    code: `main {
    1..100 -> fold 0 sum, number {
        sum + number
    } => total

    "Sum from 1 to 100 = $total" -> println
}`
  },
  {
    id: "containers",
    title: "Fixed arrays",
    category: "containers",
    input: "",
    code: `main {
    [1, 2, 3; ~] => numbers!
    numbers! -> len => count
    numbers! -> fold 0 total, value {
        total + value
    } => sum
    (count == 3 and sum == 6) -> if {
        "count = 3, sum = 6" -> println
    }
}`
  },
  {
    id: "immutable-containers",
    title: "Immutable values and fold",
    category: "containers",
    input: "",
    code: `main {
    [1, 2; ~] => initial
    [9, 2, 3; ~] => values
    values -> len => count
    values -> fold 0 sum, item {
        sum + item
    } => total
    "immutable values count = $count, sum = $total" -> println
}`
  },
  {
    id: "struct",
    title: "Struct projection",
    category: "types",
    input: "",
    code: `struct Point {
    x: Int
    y: Int
}

distanceSquared point: Point -> Int {
    point.x * point.x + point.y * point.y
}

main {
    Point { x: 3, y: 4 } -> distanceSquared => distance
    "Distance squared = $distance" -> println
}`
  },
  {
    id: "mutable-method",
    title: "Mutable struct fields",
    category: "types",
    input: "",
    code: `struct Counter {
    value: Int
}

main {
    Counter { value: 40 } => counter!
    counter!.value + 1 => counter!.value
    counter!.value + 1 => counter!.value
    counter!.value => current
    "counter = $current" -> println
}`
  },
  {
    id: "enum",
    title: "Payload enums and patterns",
    category: "types",
    input: "",
    code: `enum Reading {
    Value(Int)
    Missing
    Label(Text)
}

number reading: Reading -> Int {
    reading -> when {
        Value(value) => value
        Missing => 0
        Label(label) => 0
    }
}

kind reading: Reading -> Text {
    reading -> when {
        Value(value) => "number"
        Missing => "missing"
        Label(label) => label
    }
}

main {
    Reading.Value(42) => valueReading
    Reading.Missing => missingReading
    Reading.Label("sensor") => labelReading
    valueReading -> number => value
    valueReading -> kind => valueKind
    missingReading -> kind => missingKind
    labelReading -> kind => labelKind
    "value = $value, $valueKind" -> println
    "missing = $missingKind" -> println
    "label = $labelKind" -> println
}`
  },
  {
    id: "traits-generics",
    title: "Trait declaration and implementation",
    category: "types",
    input: "",
    code: `struct Point {
    x: Int
    y: Int
}

trait Measure {
    measure: self -> Int
}

impl Measure for Point {
    measure: self -> Int {
        self.x + self.y
    }
}

main {
    Point { x: 19, y: 23 } => point
    point.x + point.y => measured
    "trait-ready point measure = $measured" -> println
}`
  },
  {
    id: "associated-types",
    title: "Associated types",
    category: "advanced",
    input: "",
    code: `struct NumberSource {
    value: Int
}

trait Source {
    type Item
    read: self -> Item
}

impl Source for NumberSource {
    type Item = Int

    read: self -> Int {
        self.value
    }
}

main {
    NumberSource { value: 42 } => source
    source.value => answer
    "Associated-type source = $answer" -> println
}`
  },
  {
    id: "value-generics",
    title: "Compile-time value generics",
    category: "advanced",
    input: "",
    code: `keep<N> value: Int -> Int where N: Int => value

main {
    7 => kept
    "value-generic input = $kept" -> println
}`
  },
  {
    id: "result-propagation",
    title: "Result payload matching",
    category: "advanced",
    input: "",
code: `resultValue result: Result<Int, Text> -> Int {
    result -> when {
        Result<Int, Text>.Ok(value) => value
        Result<Int, Text>.Err(message) => -1
    }
}

main {
    Result<Int, Text>.Ok(42) -> resultValue => success
    "matched result value = $success" -> println
}`
  },
  {
    id: "async-await",
    title: "Structured async and await (native only)",
    category: "advanced",
    input: "",
    code: `square value: Int -> async Int {
    value * value
}

answer value: Int -> async Int {
    value
}

main {
    6 -> square -> await => squared
    42 -> answer -> await => value
    "Async values = $squared, $value" -> println
}`
  },
  {
    id: "dynamic-trait",
    title: "Owned dyn trait dispatch",
    category: "advanced",
    input: "",
    code: `struct Cat {
    value: Int
}

struct Dog {
    value: Int
}

trait Speak {
    sound: self -> Int
}

impl Speak for Cat {
    sound: self -> Int => 11
}

impl Speak for Dog {
    sound: self -> Int => 22
}

main {
    Cat { value: 1 } -> dyn<Speak> => cat!
    Dog { value: 2 } -> dyn<Speak> => dog!
    cat! -> Speak.sound => catSound
    dog! -> Speak.sound => dogSound
    "dynamic sounds = $catSound, $dogSound" -> println
}`
  },
  {
    id: "effects",
    title: "Effect capability sets",
    category: "advanced",
    input: "",
    code: `announce text: Text -> Unit uses Console {
    text -> println
}

relay text: Text -> Unit uses Console {
    text -> announce
}

main {
    "Effect sets are checked transitively." -> relay
}`
  },
  {
    id: "compile-time-collections",
    title: "Collection fold",
    category: "containers",
    input: "",
    code: `main {
    [1, 2, 3, 4, 5; ~] => numbers
    numbers -> fold 0 sum, item {
        sum + item
    } => total
    "collection count = 5, sum = $total" -> println
}`
  },
  {
    id: "deque-stack-queue",
    title: "Deque stack and queue",
    category: "containers",
    input: "",
    code: `main {
    # 1. Stack using Deque (LIFO: pushBack / popBack)
    Deque<Int>(4) => stack!
    stack! -> pushBack(10)
    stack! -> pushBack(20)
    stack! -> pushBack(30)
    stack! -> back => top
    stack! -> popBack => popped3
    stack! -> popBack => popped2

    # 2. Queue using Deque (FIFO: pushBack / popFront)
    Deque<Int>(4) => queue!
    queue! -> pushBack(100)
    queue! -> pushBack(200)
    queue! -> popFront => dequeued1

    "stack top=$top, popped=$popped3,$popped2, remaining=$(stack! -> len)" -> println
    "queue dequeued=$dequeued1, remaining=$(queue! -> len)" -> println
}`
  },
  {
    id: "dictionary-map",
    title: "Key-value dictionary",
    category: "containers",
    input: "",
    code: `main {
    {Text: Int; 4~} => scores!
    scores! -> put("alice", 100)
    scores! -> put("bob", 200)
    scores! -> putIfAbsent("alice", 999) => aliceDuplicate
    scores! -> putIfAbsent("charlie", 300) => charlieAdded

    scores!["alice"] => aliceScore
    scores!["bob"] => bobScore
    scores!["charlie"] => charlieScore
    scores! -> len => count

    "alice=$aliceScore, bob=$bobScore, charlie=$charlieScore, count=$count" -> println
    aliceDuplicate -> if {
        "aliceDuplicate=true" -> println
    } else {
        "aliceDuplicate=false" -> println
    }
    charlieAdded -> if {
        "charlieAdded=true" -> println
    } else {
        "charlieAdded=false" -> println
    }
}`
  },
  {
    id: "binary-heap",
    title: "Binary heap priority queue",
    category: "containers",
    input: "",
    code: `main {
    BinaryHeap<Int>(4) => heap!
    heap! -> push(30)
    heap! -> push(10)
    heap! -> push(50)
    heap! -> push(20)

    heap! -> peek => maxVal
    heap! -> pop => first
    heap! -> pop => second
    heap! -> pop => third
    heap! -> pop => fourth
    heap! -> len => remaining

    "peek=$maxVal, order=$first,$second,$third,$fourth, remaining=$remaining" -> println
}`
  },
  {
    id: "key-only-set",
    title: "Key-only Set",
    category: "containers",
    input: "",
    code: `main {
    Set<Int>(4) => values!
    values! -> insert(10) => first
    values! -> insert(20) => second
    values! -> insert(10) => duplicate
    values! -> contains(20) => before
    values! -> remove(20) => removed

    0 => total!
    values! -> each value {
        total! + value => total!
    }

    "first=$first duplicate=$duplicate" -> println
    "before=$before removed=$removed total=$(total!)" -> println
}`
  },
  {
    id: "readonly-references",
    title: "Readonly references",
    category: "advanced",
    input: "",
    code: `struct Pair {
    first: Int
    second: Int
}

first pair: ref Pair -> ref Int {
    pair.first
}

main {
    Pair { first: 41, second: 1 } => pair
    pair -> first => borrowed
    pair.first => value
    "Readonly-reference value = $value" -> println
}`
  },
  {
    id: "numeric-widths",
    title: "Fixed-width numeric types",
    category: "types",
    input: "",
    code: `addSmall value: Int8 -> Int8 => value + Int8(2)

main {
    Int8(40) -> addSmall => small
    UInt16(37) + UInt16(5) => unsigned

    Int(small) => smallInt
    Int(unsigned) => unsignedInt
    "Int8 = $smallInt, UInt16 = $unsignedInt" -> println
}`
  },
  {
    id: "ownership",
    title: "Move ownership",
    category: "advanced",
    input: "",
    code: `struct Point {
    x: Int
    y: Int
}

consume point: move Point -> Int {
    point.x + point.y
}

main {
    Point { x: 20, y: 22 } => ownedPoint!
    ownedPoint! -> consume => total
    "moved owned point total = $total" -> println
}`
  },
  {
    id: "raw-strings",
    title: "Raw multiline strings",
    category: "advanced",
    input: "",
    code: `main {
    """
    first "quoted" line
    C:\\raw\\path
    """ -> println

    """inline "quotes" and C:\\raw""" -> println
}`
  },
  {
    id: "sensor-stream",
    title: "Deferred sensor stream",
    category: "streams",
    input: "",
    code: `import std.sequence

struct Reading {
    sensorId: Int
    celsius: Int
}

main {
    0 => alertCount!
    0 => scannedCount!

    1..1000000000
        -> map sensorId {
            Reading {
                sensorId: sensorId
                celsius: 20 + ((sensorId % 97) * 17) % 40
            }
        }
        -> tap reading {
            reading.sensorId => scannedCount!
        }
        -> filter reading {
            reading.celsius >= 57
        }
        -> take(5)
        -> each alert {
            alertCount! + 1 => alertCount!
            "Alert $(alertCount!): sensor $(alert.sensorId) = $(alert.celsius) C" -> println
        }

    "Stopped after scanning $(scannedCount!) of 1 billion values" -> println
}`
  },
  {
    id: "nested-stream",
    title: "flatMap, skip, and take",
    category: "streams",
    input: "",
    code: `import std.sequence

main {
    0 => scanned!

    1..10
        -> beforeEach outer {
        }
        -> flatMap(1..10) outer, inner {
            outer * 10 + inner
        }
        -> tap value {
            scanned! + 1 => scanned!
        }
        -> skip(3)
        -> take(4)
        -> each value {
            "$value" -> println
        }

    "Scanned = $(scanned!)" -> println
}`
  },
  {
    id: "risk-stream",
    title: "Stateful scan stream",
    category: "streams",
    input: "",
    code: `import std.sequence

struct Transaction {
    id: Int
    amount: Int
}

struct AccountState {
    lastTransactionId: Int
    withdrawnToday: Int
}

main {
    0 => scanned!

    1..1000000000
        -> map id {
            Transaction {
                id: id
                amount: 100 + (id % 7) * 50
            }
        }
        -> tap transaction {
            scanned! + 1 => scanned!
        }
        -> scan(AccountState {
            lastTransactionId: 0
            withdrawnToday: 0
        }) account, transaction {
            AccountState {
                lastTransactionId: transaction.id
                withdrawnToday: account.withdrawnToday + transaction.amount
            }
        }
        -> filter account {
            account.withdrawnToday > 1000
        }
        -> take(5)
        -> each warning {
            "Warning: transaction $(warning.lastTransactionId), total $(warning.withdrawnToday)" -> println
        }

    "Scanned = $(scanned!)" -> println
}`
  },
  {
    id: "flow-junction-tour",
    title: "Flow junction tour",
    category: "junctions",
    input: "",
    code: `double value: Int -> Int => value * 2
shift value: Int -> Int => value + 1
combine parts: (doubled: Int, shifted: Int) -> Int => parts.doubled + parts.shifted
audit value: Int -> Unit uses Console => "audit=$value" -> println

main {
    6
        -> branch {
            doubled: -> double
            shifted: -> shift
        }
        -> combine
        -> tap {
            -> audit
        }
        => result

    "result=$result" -> println
}`
  },
  {
    id: "flow-branch",
    title: "Sequential named branch",
    category: "junctions",
    input: "",
    code: `double value: Int -> Int => value * 2
increment value: Int -> Int => value + 1
combine parts: (doubled: Int, incremented: Int) -> Int => parts.doubled + parts.incremented

main {
    5
        -> branch {
            doubled: -> double
            incremented: -> increment
        }
        -> combine
        => total
    "$total" -> println
}`
  },
  {
    id: "flow-branch-order",
    title: "Ordered multistage branch",
    category: "junctions",
    input: "",
    code: `first value: Int -> Int uses Console {
    "first" -> println
    value + 1
}

second value: Int -> Int uses Console {
    "second" -> println
    value * 2
}

square value: Int -> Int => value * value
sum values: (left: Int, right: Int) -> Int => values.left + values.right

main {
    3
        -> branch {
            left: -> first -> square
            right: -> second
        }
        -> sum
        => total
    "$total" -> println
}`
  },
  {
    id: "flow-tap",
    title: "Value-preserving tap",
    category: "junctions",
    input: "",
    code: `double value: Int -> Int => value * 2
writeAudit value: Int -> Unit uses Console => "side=$value" -> println
increment value: Int -> Int => value + 1

main {
    9
        -> tap {
            -> double
            -> writeAudit
        }
        -> increment
        => result
    "$result" -> println
}`
  },
  {
    id: "flow-parallel-branch",
    title: "Native-only parallel branch diagnostic",
    category: "junctions",
    input: "",
    code: `double value: Int -> Int => value * 2
square value: Int -> Int => value * value

main {
    7 -> parallel branch {
        doubled: ref -> double
        squared: ref -> square
    } => results

    "doubled=$(results.doubled)" -> println
    "squared=$(results.squared)" -> println
}`
  },
  {
    id: "labeled-product",
    title: "Labeled product",
    category: "junctions",
    input: "",
    code: `weighted pair: (left: Int, right: Int) -> Int => pair.left * 10 + pair.right

main {
    (left: 4, right: 2) => pair
    pair.left => left
    pair.right => right
    pair -> weighted => total
    "left=$left, right=$right, total=$total" -> println
}`
  },
  {
    id: "ordinary-product",
    title: "Ordinary product",
    category: "junctions",
    input: "",
    code: `sum values: (Int, Int, Int) -> Int => values._0 + values._1 + values._2

main {
    (10, 20, 30) -> sum => total
    "$total" -> println
}`
  },
  {
    id: "stream-partition",
    title: "First-match partition",
    category: "junctions",
    input: "",
    code: `import std.sequence

makeValues values: Range -> Stream<Int> {
    values -> defer
}

main {
    1..6 -> makeValues => values
    values -> partition value {
        even: when value % 2 == 0
        large: when value >= 3
        other: else
    } => routed

    routed.even -> each value { "even=$value" -> println }
    routed.large -> each value { "large=$value" -> println }
    routed.other -> each value { "other=$value" -> println }
}`
  },
  {
    id: "stream-zip",
    title: "Shortest-input zip",
    category: "junctions",
    input: "",
    code: `import std.sequence

makeValues values: Range -> Stream<Int> {
    values -> defer
}

main {
    1..3 -> makeValues => left
    10..14 -> makeValues => right
    (left: left, right: right) -> zip => paired
    paired -> each pair {
        "$(pair.left)+$(pair.right)" -> println
    }
}`
  },
  {
    id: "stream-merge",
    title: "Availability-ordered merge",
    category: "junctions",
    input: "",
    code: `import std.sequence

makeValues values: Range -> Stream<Int> {
    values -> defer
}

main {
    1..3 -> makeValues => first
    10..12 -> makeValues => second
    (first, second) -> merge => merged
    merged -> each value { "$value" -> println }
}`
  },
  {
    id: "stream-concat-latest",
    title: "Concat and latest policies",
    category: "junctions",
    input: "",
    code: `import std.sequence

makeValues values: Range -> Stream<Int> {
    values -> defer
}

main {
    1..2 -> makeValues => firstConcat
    4..5 -> makeValues => secondConcat
    (firstConcat, secondConcat) -> concat => concatenated
    concatenated -> each value { "concat=$value" -> println }

    1..2 -> makeValues => left
    10..12 -> makeValues => right
    (left: left, right: right) -> latest => current
    current -> each pair {
        "latest=$(pair.left)+$(pair.right)" -> println
    }
}`
  }
];

const categoryLabels: Record<Locale, Record<Category, string>> = {
  en: {
    basics: "Basics",
    flow: "Functions and flow",
    control: "Control flow",
    containers: "Containers",
    types: "Types and methods",
    advanced: "Advanced types",
    streams: "Deferred streams",
    junctions: "New in 0.4 · Flow junctions"
  },
  ko: {
    basics: "기초",
    flow: "함수와 흐름",
    control: "제어 흐름",
    containers: "컨테이너",
    types: "타입과 메서드",
    advanced: "고급 타입",
    streams: "지연 스트림",
    junctions: "0.4 새 기능 · 흐름 분기와 합류"
  },
  ja: {
    basics: "基本",
    flow: "関数とフロー",
    control: "制御フロー",
    containers: "コンテナ",
    types: "型とメソッド",
    advanced: "高度な型",
    streams: "遅延ストリーム",
    junctions: "0.4 新機能 · フローの分岐と合流"
  },
  zh: {
    basics: "基础",
    flow: "函数与流",
    control: "控制流",
    containers: "容器",
    types: "类型与方法",
    advanced: "高级类型",
    streams: "延迟流",
    junctions: "0.4 新功能 · 流的分支与合并"
  }
};

const descriptions: Record<Locale, Record<string, string>> = {
  en: {
    hello: "Comments, immutable bindings, string interpolation, and output.",
    "main-block": "Declare reusable functions before the program's explicit main entry block.",
    flow: "Pipe values through named-input, expression-bodied, and multi-argument functions.",
    "local-functions": "Functions can be nested and capture an outer immutable value.",
    arithmetic: "Arithmetic, comparisons, Boolean operators, parentheses, if, and else.",
    input: "readInt consumes one line from the input panel for each call.",
    loop: "Mutable bindings use ! and can drive a while loop.",
    when: "Choose a branch with ordered conditions and an exhaustive else arm.",
    "each-repeat": "Iterate every value in an inclusive range with each.",
    "custom-block": "Declare a user block parameter and invoke it with yield.",
    fold: "Reduce a range directly without allocating an intermediate collection.",
    containers: "Create a growable array and combine len with fold.",
    "immutable-containers": "Build immutable array values and reduce the selected value with fold.",
    struct: "Nominal structs, Self returns, member access, and impl methods.",
    "mutable-method": "Update a mutable struct field and print the value produced by two updates.",
    enum: "Declare payload and payload-free enum variants.",
    "traits-generics": "Declare a trait implementation and use the same concrete data in main.",
    "associated-types": "Declare a trait associated type and use its concrete source value in main.",
    "value-generics": "Declare an Int-valued compile-time generic parameter.",
    "result-propagation": "Match a Result payload and print the value selected by the matching arm.",
    "async-await": "This example uses structured async functions, which run on native targets.",
    "dynamic-trait": "Declare the types and implementations used by an owned dyn trait value.",
    effects: "Declare transitive Console capabilities with a checked uses clause.",
    "compile-time-collections": "Create a collection and print its actual fold result.",
    "deque-stack-queue": "Use Deque as a double-ended ring buffer for LIFO stack (pushBack/popBack) and FIFO queue (pushBack/popFront).",
    "dictionary-map": "Store key-value pairs in a hash map with single-probe put, get, and putIfAbsent.",
    "binary-heap": "Maintain a priority queue with BinaryHeap for max-element peek and ordered pop.",
    "key-only-set": "Use the key-only Swiss Set with single-probe insertion, membership, removal, and direct iteration.",
    "readonly-references": "Declare a readonly projected reference without transferring ownership.",
    "numeric-widths": "Use signed and unsigned integer types with explicit widths.",
    ownership: "Move a named owner into a consuming function and print the consumed value.",
    "raw-strings": "Triple-quoted strings preserve quotes, backslashes, and interpolation markers.",
    "sensor-stream": "Fuse map, tap, filter, take, and each; only 54 of one billion values are pulled.",
    "nested-stream": "Cancel nested flatMap sources as soon as the downstream take limit is met.",
    "risk-stream": "Carry state through scan without materializing intermediate collections.",
    "flow-junction-tour": "Split one value, rejoin labeled results, observe it with tap, and keep flowing.",
    "flow-branch": "Fan one value into ordered named arms and rejoin their labeled results.",
    "flow-branch-order": "Run multistage branch arms in source order before rejoining.",
    "flow-tap": "Run side stages left to right while preserving the outer value.",
    "flow-parallel-branch": "Inspect the explicit native parallel form and the browser target's worker-pool capability diagnostic.",
    "labeled-product": "Bind named structural fields and pass them across a function boundary.",
    "ordinary-product": "Join positional values and access them through canonical _N fields.",
    "stream-partition": "Route each item to exactly one first-matching labeled stream.",
    "stream-zip": "Combine labeled stream items and stop at the shortest input.",
    "stream-merge": "Interleave cold streams by fair availability order.",
    "stream-concat-latest": "Compare ordered concat with update-driven latest products."
  },
  ko: {
    hello: "주석, 불변 바인딩, 문자열 보간, 출력을 함께 보여줍니다.",
    "main-block": "명시적인 main 진입 블록 앞에 재사용할 함수를 선언합니다.",
    flow: "이름 있는 입력, 식 본문, 다중 인자 함수를 값 흐름으로 연결합니다.",
    "local-functions": "함수를 중첩하고 바깥 불변 값을 캡처할 수 있습니다.",
    arithmetic: "산술, 비교, 불리언 연산자, 괄호, if와 else 예제입니다.",
    input: "readInt를 호출할 때마다 입력 패널에서 한 줄씩 소비합니다.",
    loop: "!가 붙은 가변 바인딩으로 while 반복을 구동합니다.",
    when: "순서가 있는 조건과 else로 한 분기를 선택합니다.",
    "each-repeat": "each로 포함 범위의 모든 값을 순회합니다.",
    "custom-block": "사용자 블록 매개변수를 선언하고 yield로 호출합니다.",
    fold: "중간 컬렉션 없이 범위를 직접 축약합니다.",
    containers: "가변 배열을 만들고 len과 fold를 조합합니다.",
    "immutable-containers": "불변 배열 값을 만들고 선택한 값을 fold로 축약합니다.",
    struct: "명목 구조체, Self 반환, 멤버 접근, impl 메서드를 보여줍니다.",
    "mutable-method": "가변 구조체 필드를 두 번 갱신하고 실제 결과를 출력합니다.",
    enum: "페이로드가 있는 variant와 없는 variant를 선언합니다.",
    "traits-generics": "trait 구현을 선언하고 main에서 같은 구체 데이터를 사용합니다.",
    "associated-types": "trait 연관 타입을 선언하고 main에서 구체 소스 값을 사용합니다.",
    "value-generics": "Int 값을 받는 컴파일타임 제네릭 매개변수를 선언합니다.",
    "result-propagation": "Result 페이로드를 패턴 매칭하고 선택된 실제 값을 출력합니다.",
    "async-await": "구조화된 비동기 함수 예제는 네이티브 컴파일러에서 실행할 수 있습니다.",
    "dynamic-trait": "소유 dyn trait에 필요한 타입과 구현을 선언합니다.",
    effects: "uses 절로 전이되는 Console 능력을 선언합니다.",
    "compile-time-collections": "컬렉션을 만들고 실제 fold 결과를 출력합니다.",
    "deque-stack-queue": "Deque를 양방향 링 버퍼로 사용하여 LIFO 스택(pushBack/popBack)과 FIFO 큐(pushBack/popFront)를 구현합니다.",
    "dictionary-map": "put, 인덱싱 조회, putIfAbsent를 사용하여 해시 딕셔너리에 키-값 쌍을 저장하고 관리합니다.",
    "binary-heap": "BinaryHeap 우선순위 큐로 최대값 peek 및 정렬된 pop을 수행합니다.",
    "key-only-set": "키만 저장하는 Swiss Set의 삽입, 멤버십, 삭제, 직접 순회를 실행합니다.",
    "readonly-references": "소유권을 옮기지 않는 읽기 전용 투영 참조를 선언합니다.",
    "numeric-widths": "명시적 폭의 부호·무부호 정수 타입을 사용합니다.",
    ownership: "이름 있는 소유자를 소비 함수로 이동하고 소비한 값을 출력합니다.",
    "raw-strings": "삼중 따옴표 문자열은 따옴표, 역슬래시, 보간 표식을 그대로 보존합니다.",
    "sensor-stream": "map·tap·filter·take·each를 융합해 10억 개 중 54개만 당겨옵니다.",
    "nested-stream": "downstream take 한도에 도달하면 중첩 flatMap upstream 전체를 취소합니다.",
    "risk-stream": "중간 컬렉션을 만들지 않고 scan으로 상태를 전달합니다.",
    "flow-junction-tour": "한 값을 나누고 라벨 결과를 합친 뒤 tap으로 관찰하며 계속 흘려보냅니다.",
    "flow-branch": "한 값을 순서 있는 이름 분기로 나누고 라벨 결과를 다시 합칩니다.",
    "flow-branch-order": "다단계 분기를 소스 순서대로 실행한 뒤 다시 합칩니다.",
    "flow-tap": "바깥 값을 유지하며 부수 단계를 왼쪽에서 오른쪽으로 실행합니다.",
    "flow-parallel-branch": "명시적 네이티브 병렬 형식과 브라우저 대상의 worker pool capability 진단을 확인합니다.",
    "labeled-product": "이름 있는 구조 필드를 바인딩하고 함수 경계를 넘겨 전달합니다.",
    "ordinary-product": "위치 기반 값을 합치고 표준 _N 필드로 접근합니다.",
    "stream-partition": "각 항목을 처음 일치하는 하나의 라벨 스트림으로 보냅니다.",
    "stream-zip": "라벨 스트림 항목을 합치고 가장 짧은 입력에서 멈춥니다.",
    "stream-merge": "cold 스트림을 공정한 가용 순서로 교차합니다.",
    "stream-concat-latest": "입력 순서 concat과 갱신 기반 latest를 비교합니다."
  },
  ja: {
    hello: "コメント、不変バインド、文字列補間、出力を示します。",
    "main-block": "明示的な main エントリーブロックの前に再利用する関数を宣言します。",
    flow: "名前付き入力、式本体、複数引数の関数へ値を流します。",
    "local-functions": "関数を入れ子にし、外側の不変値をキャプチャできます。",
    arithmetic: "算術、比較、論理演算子、括弧、if、else の例です。",
    input: "readInt の呼び出しごとに入力欄から1行を消費します。",
    loop: "! 付きの可変バインドで while を駆動します。",
    when: "順序付き条件と else で1つの分岐を選びます。",
    "each-repeat": "each で包含範囲の全値を反復します。",
    "custom-block": "ユーザーブロック引数を宣言し、yield で呼び出します。",
    fold: "中間コレクションを作らず範囲を畳み込みます。",
    containers: "可変配列を作り、len と fold を組み合わせます。",
    "immutable-containers": "不変配列を作成し、fold の実際の結果を出力します。",
    struct: "構造体、Self、メンバーアクセス、impl メソッドの例です。",
    "mutable-method": "可変構造体フィールドを2回更新し、実際の値を出力します。",
    enum: "ペイロード有無の enum バリアントを宣言します。",
    "traits-generics": "trait 実装を宣言し、main で同じ具体データを使用します。",
    "associated-types": "trait の関連型を宣言し、main で具体的なソース値を使用します。",
    "value-generics": "Int 値のコンパイル時ジェネリック引数を宣言します。",
    "result-propagation": "Result のペイロードを照合し、選択された値を出力します。",
    "async-await": "構造化された async 関数の例はネイティブで実行できます。",
    "dynamic-trait": "所有 dyn trait に必要な型と実装を宣言します。",
    effects: "uses 句で推移的な Console 能力を宣言します。",
    "compile-time-collections": "コレクションを作成し、実際の fold 結果を出力します。",
    "deque-stack-queue": "Deque をリングバッファとして使い、LIFO スタック(pushBack/popBack)と FIFO キュー(pushBack/popFront)を実装します。",
    "dictionary-map": "put、インデックス参照、putIfAbsent を使いハッシュマップでキーと値を管理します。",
    "binary-heap": "BinaryHeap 優先度付きキューで最大値の peek および整列 pop を実行します。",
    "key-only-set": "キーのみを格納する Swiss Set の挿入、包含、削除、直接反復を実行します。",
    "readonly-references": "所有権を移さない読み取り専用投影参照を宣言します。",
    "numeric-widths": "幅を明示した符号付き・符号なし整数型を使います。",
    ownership: "名前付き所有者を消費関数へ移動し、消費した値を出力します。",
    "raw-strings": "三重引用符は引用符、バックスラッシュ、補間記号を保持します。",
    "sensor-stream": "10億件を生成せず必要な54件だけを上流から取得します。",
    "nested-stream": "take の上限で入れ子の flatMap 全体を停止します。",
    "risk-stream": "中間コレクションなしで scan に状態を渡します。",
    "flow-junction-tour": "1つの値を分け、ラベル付き結果を再結合し、tap で観察して流し続けます。",
    "flow-branch": "1つの値を順序付き名前分岐へ流し、ラベル付き結果を再結合します。",
    "flow-branch-order": "多段分岐をソース順に実行して再結合します。",
    "flow-tap": "外側の値を保ちながら副作用段を左から右へ実行します。",
    "flow-parallel-branch": "明示的なネイティブ並列形式とブラウザー対象の worker pool capability 診断を確認します。",
    "labeled-product": "名前付き構造フィールドを関数境界越しに渡します。",
    "ordinary-product": "位置値を結合し、標準 _N フィールドで参照します。",
    "stream-partition": "各項目を最初に一致した1つのラベル付きストリームへ送ります。",
    "stream-zip": "ラベル付き入力を結合し、最短入力で停止します。",
    "stream-merge": "cold ストリームを公平な利用可能順で交互に流します。",
    "stream-concat-latest": "入力順 concat と更新駆動 latest を比較します。"
  },
  zh: {
    hello: "展示注释、不可变绑定、字符串插值和输出。",
    "main-block": "在显式 main 入口块之前声明可复用函数。",
    flow: "让值流经命名输入、表达式函数和多参数函数。",
    "local-functions": "函数可以嵌套并捕获外部不可变值。",
    arithmetic: "算术、比较、布尔运算、括号、if 与 else。",
    input: "每次调用 readInt 都会从输入面板消费一行。",
    loop: "带 ! 的可变绑定可以驱动 while 循环。",
    when: "按顺序检查条件，并用 else 选择一个分支。",
    "each-repeat": "使用 each 遍历闭区间中的每个值。",
    "custom-block": "声明用户代码块参数，并用 yield 调用它。",
    fold: "不创建中间集合，直接归约一个范围。",
    containers: "创建动态数组，并组合使用 len 与 fold。",
    "immutable-containers": "创建不可变数组，并输出实际的 fold 结果。",
    struct: "名义结构体、Self 返回、成员访问与 impl 方法。",
    "mutable-method": "两次更新可变结构体字段并输出实际值。",
    enum: "声明带载荷和不带载荷的 enum 变体。",
    "traits-generics": "声明 trait 实现，并在 main 中使用同一具体数据。",
    "associated-types": "声明 trait 关联类型，并在 main 中使用具体源值。",
    "value-generics": "声明接收 Int 值的编译期泛型参数。",
    "result-propagation": "匹配 Result 载荷并输出所选分支的实际值。",
    "async-await": "结构化异步函数示例可在原生目标上运行。",
    "dynamic-trait": "声明拥有的 dyn trait 所需的类型与实现。",
    effects: "通过 uses 子句声明可传递的 Console 能力。",
    "compile-time-collections": "创建集合并输出实际的 fold 结果。",
    "deque-stack-queue": "使用 Deque 作为双端环形缓冲区实现 LIFO 栈（pushBack/popBack）与 FIFO 队列（pushBack/popFront）。",
    "dictionary-map": "使用 put、索引查询与 putIfAbsent 在哈希字典中存储与管理键值对。",
    "binary-heap": "使用 BinaryHeap 优先队列进行最大值 peek 与有序 pop。",
    "key-only-set": "运行仅存键的 Swiss Set 的插入、成员检查、删除与直接迭代。",
    "readonly-references": "声明不转移所有权的只读投影引用。",
    "numeric-widths": "使用显式宽度的有符号和无符号整数类型。",
    ownership: "将命名所有者移动到消费函数并输出消费后的值。",
    "raw-strings": "三引号字符串保留引号、反斜杠和插值标记。",
    "sensor-stream": "融合多个操作，只从十亿个值中拉取所需的54个。",
    "nested-stream": "达到 take 上限后立即取消整个嵌套 flatMap。",
    "risk-stream": "通过 scan 传递状态，不生成中间集合。",
    "flow-junction-tour": "拆分一个值、合并带标签的结果，并通过 tap 观察后继续流动。",
    "flow-branch": "将一个值送入有序命名分支，再合并带标签的结果。",
    "flow-branch-order": "按源码顺序运行多阶段分支后再合并。",
    "flow-tap": "保留外层值，同时从左到右执行旁路阶段。",
    "flow-parallel-branch": "查看显式原生并行形式以及浏览器目标的 worker pool capability 诊断。",
    "labeled-product": "绑定命名结构字段并跨函数边界传递。",
    "ordinary-product": "合并位置值并通过标准 _N 字段访问。",
    "stream-partition": "把每个项目送入第一个匹配的唯一标签流。",
    "stream-zip": "合并带标签的流项目，并在最短输入结束。",
    "stream-merge": "按公平的可用顺序交错 cold 流。",
    "stream-concat-latest": "比较按输入排序的 concat 与更新驱动的 latest。"
  }
};

const localizedTitles: Record<Exclude<Locale, "en">, Record<string, string>> = {
  ko: {
    hello: "인사와 문자열 보간",
    "main-block": "선언과 main",
    arithmetic: "표현식과 논리",
    input: "표준 입력",
    flow: "흐름 중심 함수",
    "local-functions": "지역 함수",
    loop: "가변 while",
    when: "조건 when",
    "each-repeat": "범위 each",
    "custom-block": "사용자 블록과 yield",
    fold: "범위 fold",
    containers: "동적 배열",
    "immutable-containers": "불변 값과 fold",
    "compile-time-collections": "컬렉션 fold",
    "deque-stack-queue": "Deque 스택과 큐",
    "dictionary-map": "키-값 딕셔너리",
    "binary-heap": "BinaryHeap 우선순위 큐",
    "key-only-set": "키 전용 Set",
    struct: "구조체 투영",
    "mutable-method": "가변 구조체 필드",
    enum: "페이로드 enum",
    "traits-generics": "trait 구현",
    "numeric-widths": "고정 폭 숫자 타입",
    "associated-types": "연관 타입",
    "value-generics": "컴파일타임 값 제네릭",
    "result-propagation": "Result 페이로드 매칭",
    "async-await": "구조화된 async와 await (네이티브 전용)",
    "dynamic-trait": "소유 dyn trait",
    effects: "효과 능력 집합",
    "readonly-references": "읽기 전용 참조",
    ownership: "move 소유권",
    "raw-strings": "원시 여러 줄 문자열",
    "sensor-stream": "지연 센서 스트림",
    "nested-stream": "flatMap, skip, take",
    "risk-stream": "상태 기반 scan 스트림",
    "flow-junction-tour": "흐름 분기·합류 둘러보기",
    "flow-branch": "순차 이름 분기",
    "flow-branch-order": "순서 보장 다단계 분기",
    "flow-tap": "값 보존 tap",
    "flow-parallel-branch": "네이티브 전용 parallel branch 진단",
    "labeled-product": "라벨 product",
    "ordinary-product": "일반 product",
    "stream-partition": "첫 일치 partition",
    "stream-zip": "최단 입력 zip",
    "stream-merge": "가용 순서 merge",
    "stream-concat-latest": "concat과 latest 정책"
  },
  ja: {
    hello: "挨拶と文字列補間",
    "main-block": "宣言と main",
    arithmetic: "式と論理",
    input: "標準入力",
    flow: "フロー中心の関数",
    "local-functions": "ローカル関数",
    loop: "可変 while",
    when: "条件 when",
    "each-repeat": "範囲 each",
    "custom-block": "ユーザーブロックと yield",
    fold: "範囲 fold",
    containers: "動的配列",
    "immutable-containers": "不変値と fold",
    "compile-time-collections": "コレクション fold",
    "deque-stack-queue": "Deque スタックとキュー",
    "dictionary-map": "キー値ディクショナリ",
    "binary-heap": "BinaryHeap 優先度付きキュー",
    "key-only-set": "キー専用 Set",
    struct: "構造体の投影",
    "mutable-method": "可変構造体フィールド",
    enum: "ペイロード enum",
    "traits-generics": "trait 実装",
    "numeric-widths": "固定幅数値型",
    "associated-types": "関連型",
    "value-generics": "コンパイル時値ジェネリック",
    "result-propagation": "Result ペイロード照合",
    "async-await": "構造化 async と await（ネイティブ専用）",
    "dynamic-trait": "所有 dyn trait",
    effects: "エフェクト能力集合",
    "readonly-references": "読み取り専用参照",
    ownership: "move 所有権",
    "raw-strings": "生の複数行文字列",
    "sensor-stream": "遅延センサーストリーム",
    "nested-stream": "flatMap、skip、take",
    "risk-stream": "状態付き scan ストリーム",
    "flow-junction-tour": "フロー分岐・合流ツアー",
    "flow-branch": "順次名前付き分岐",
    "flow-branch-order": "順序付き多段分岐",
    "flow-tap": "値を保つ tap",
    "flow-parallel-branch": "ネイティブ専用 parallel branch 診断",
    "labeled-product": "ラベル付き product",
    "ordinary-product": "通常の product",
    "stream-partition": "最初一致 partition",
    "stream-zip": "最短入力 zip",
    "stream-merge": "利用可能順 merge",
    "stream-concat-latest": "concat と latest"
  },
  zh: {
    hello: "问候与字符串插值",
    "main-block": "声明与 main",
    arithmetic: "表达式与逻辑",
    input: "标准输入",
    flow: "流式函数",
    "local-functions": "局部函数",
    loop: "可变 while",
    when: "条件 when",
    "each-repeat": "区间 each",
    "custom-block": "用户代码块与 yield",
    fold: "区间 fold",
    containers: "动态数组",
    "immutable-containers": "不可变值与 fold",
    "compile-time-collections": "集合 fold",
    "deque-stack-queue": "Deque 栈与队列",
    "dictionary-map": "键值字典",
    "binary-heap": "BinaryHeap 优先队列",
    "key-only-set": "仅键 Set",
    struct: "结构体投影",
    "mutable-method": "可变结构体字段",
    enum: "带载荷的 enum",
    "traits-generics": "trait 实现",
    "numeric-widths": "定宽数值类型",
    "associated-types": "关联类型",
    "value-generics": "编译期值泛型",
    "result-propagation": "Result 载荷匹配",
    "async-await": "结构化 async 与 await（仅限原生目标）",
    "dynamic-trait": "拥有的 dyn trait",
    effects: "效果能力集合",
    "readonly-references": "只读引用",
    ownership: "move 所有权",
    "raw-strings": "原始多行字符串",
    "sensor-stream": "延迟传感器流",
    "nested-stream": "flatMap、skip 与 take",
    "risk-stream": "有状态 scan 流",
    "flow-junction-tour": "流分支与合并导览",
    "flow-branch": "顺序命名分支",
    "flow-branch-order": "有序多阶段分支",
    "flow-tap": "保值 tap",
    "flow-parallel-branch": "仅限原生的 parallel branch 诊断",
    "labeled-product": "标签 product",
    "ordinary-product": "普通 product",
    "stream-partition": "首个匹配 partition",
    "stream-zip": "最短输入 zip",
    "stream-merge": "可用顺序 merge",
    "stream-concat-latest": "concat 与 latest"
  }
};

export function getSamples(locale: Locale): Sample[] {
  return definitions.map((sample, index) => ({
    ...sample,
    title: locale === "en" ? sample.title : localizedTitles[locale][sample.id] ?? sample.title,
    category: categoryLabels[locale][sample.category],
    kicker: `${String(index + 1).padStart(2, "0")} · ${categoryLabels[locale][sample.category]}`,
    description: descriptions[locale][sample.id] ?? descriptions.en[sample.id]
  }));
}
