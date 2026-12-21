function Observe-Descendants([int]$RootProcessId, [datetime]$RootStartedUtc, [hashtable]$Observed) {
    # ParentProcessId survives the parent. Compare creation times at every
    # edge, and revisit live parents even if an earlier poll saw them.
    # Win32_Process.CreationDate has microsecond precision.
    $RootStartedUtc = $RootStartedUtc.AddTicks(-($RootStartedUtc.Ticks % 10))
    $rows = @(Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,CreationDate -ErrorAction Stop)
    $children = @{}
    $live = @{}
    foreach ($row in $rows) {
        $id = [int]$row.ProcessId
        $parent = [int]$row.ParentProcessId
        $live[$id] = $row.CreationDate.ToUniversalTime()
        if (-not $children.ContainsKey($parent)) { $children[$parent] = [Collections.Generic.List[int]]::new() }
        $children[$parent].Add($id)
    }
    $frontier = [Collections.Generic.Queue[int]]::new()
    # A recycled root PID must not add children of the replacement process.
    # After the real root exits we still want its surviving children.
    if (-not $live.ContainsKey($RootProcessId) -or $live[$RootProcessId] -eq $RootStartedUtc) {
        $frontier.Enqueue($RootProcessId)
    }
    foreach ($id in $Observed.Keys) {
        if ($live[$id] -eq $Observed[$id]) { $frontier.Enqueue($id) }
    }
    while ($frontier.Count -gt 0) {
        $parent = $frontier.Dequeue()
        $start = if ($parent -eq $RootProcessId) { $RootStartedUtc } else { $Observed[$parent] }
        foreach ($id in $children[$parent]) {
            if ($id -eq $RootProcessId -or $live[$id] -lt $start -or $Observed[$id] -eq $live[$id]) { continue }
            $Observed[$id] = $live[$id]
            $frontier.Enqueue($id)
        }
    }
}

function Get-LiveDescendants([hashtable]$Observed) {
    if ($Observed.Count -eq 0) { return }
    foreach ($row in Get-CimInstance Win32_Process -Property ProcessId,CreationDate -ErrorAction Stop) {
        $id = [int]$row.ProcessId
        if ($Observed.ContainsKey($id) -and $Observed[$id] -eq $row.CreationDate.ToUniversalTime()) { $id }
    }
}
