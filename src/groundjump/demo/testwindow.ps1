# The Groundjump test window: a pretend mail and board-game app. It sends nothing anywhere.
# Every change is written to the state file, so tests check what really happened in the app.
param([Parameter(Mandatory)][string]$StateFile, [switch]$Background)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms -TypeDefinition @'
using System.Windows.Forms;
public class QuietForm : Form { public bool Quiet; protected override bool ShowWithoutActivation { get { return Quiet; } } }
'@
[System.Windows.Forms.Application]::EnableVisualStyles()
$state = [ordered]@{ ready = $false; to = ''; subject = ''; body = ''; password = ''; urgent = $false; folder = ''; sent = @(); deleted = 0; moves = @(); move_ms = @(); games = 0; scroll = 0; keys = ''
  target = ''; last_target = ''; targets_total = 0; targets_hit = 0; targets_wrong = 0; target_ms = @()
  next_presses = 0; next_ms = @(); next_wrong = 0 }
function Save { $tmp = "$StateFile.tmp"; $state | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 $tmp; Move-Item -Force $tmp $StateFile }
$f = New-Object QuietForm
$f.Quiet = [bool]$Background
$f.Text = 'Groundjump Test Window'; $f.StartPosition = 'Manual'; $f.Location = '80,80'; $f.ClientSize = '640,560'
$f.Font = New-Object System.Drawing.Font 'Segoe UI', 10
function Add($type, $name, $x, $y, $w, $h, $text) {
  $c = New-Object "System.Windows.Forms.$type"; $c.Name = ($name -replace '\W', ''); $c.AccessibleName = $name
  $c.SetBounds($x, $y, $w, $h); if ($null -ne $text) { $c.Text = $text }; $f.Controls.Add($c); $c
}
$null = Add Label 'To label' 16 18 60 24 'To'
$to = Add TextBox 'To' 90 16 340 26; $to.Add_TextChanged({ $state.to = $to.Text; Save })
$null = Add Label 'Subject label' 16 52 70 24 'Subject'
$subject = Add TextBox 'Subject' 90 50 340 26; $subject.Add_TextChanged({ $state.subject = $subject.Text; Save })
$body = Add TextBox 'Message body' 16 88 414 150; $body.Multiline = $true; $body.AcceptsReturn = $true; $body.ScrollBars = 'Vertical'
$body.Add_TextChanged({ $state.body = $body.Text; Save })
$urgent = Add CheckBox 'Urgent' 16 248 100 26 'Urgent'; $urgent.Add_CheckedChanged({ $state.urgent = $urgent.Checked; Save })
$folder = Add ComboBox 'Folder' 130 248 140 26; $folder.DropDownStyle = 'DropDownList'; 'Work', 'Home', 'Travel' | % { $null = $folder.Items.Add($_) }
$folder.Add_SelectedIndexChanged({ $state.folder = [string]$folder.SelectedItem; Save })
$send = Add Button 'Send' 290 246 66 30 'Send'
$send.Add_Click({ $state.sent += , @{ to = $to.Text; subject = $subject.Text; body = $body.Text; urgent = $urgent.Checked }; $status.Text = "Sent to $($to.Text)"; Save })
$delete = Add Button 'Delete draft' 364 246 100 30 'Delete draft'
$delete.Add_Click({ $state.deleted += 1; $to.Text = ''; $subject.Text = ''; $body.Text = ''; $status.Text = 'Draft deleted'; Save })
$password = Add TextBox 'Password' 480 16 140 26; $password.UseSystemPasswordChar = $true; $password.Add_TextChanged({ $state.password = $password.Text; Save })
$ask = Add Button 'Show dialog' 480 50 140 30 'Show dialog'
$ask.Add_Click({ $null = [System.Windows.Forms.MessageBox]::Show($f, 'This is a test dialog.', 'Test dialog', 'OKCancel') })
$list = Add ListBox 'Inbox' 480 88 144 150; 1..60 | % { $null = $list.Items.Add("Message $_") }
$timer = New-Object System.Windows.Forms.Timer; $timer.Interval = 50
$timer.Add_Tick({ if ($state.scroll -ne $list.TopIndex) { $state.scroll = $list.TopIndex; Save } }); $timer.Start()
$new = Add Button 'New game' 16 300 110 32 'New game'
$cells = @()
$clear = { foreach ($b in $script:cells) { $b.Text = '-'; $b.AccessibleDescription = 'empty' } }
$script:mode = ''  # '' (plain board), 'targets' or 'next': set by the Start buttons below
$new.Add_Click({ & $clear; $state.games += 1; $state.moves = @(); $state.move_ms = @(); $script:mode = ''; $status.Text = 'New game: X to move'; Save })
$names = 'Top left', 'Top centre', 'Top right', 'Middle left', 'Centre', 'Middle right', 'Bottom left', 'Bottom centre', 'Bottom right'
for ($i = 0; $i -lt 9; $i++) {
  $b = Add Button $names[$i] (150 + 64 * ($i % 3)) (300 + 64 * [math]::Floor($i / 3)) 60 60 '-'
  $b.Add_Click({
    if ($script:mode -eq 'targets') { Press-Target $this.AccessibleName; return }
    if ($script:mode -eq 'next') { $state.next_wrong += 1; $status.Text = 'Wrong: that is not Next'; Save; return }
    if ($this.Text -eq '-') { $mark = if ($state.moves.Count % 2) { 'O' } else { 'X' }; $this.Text = $mark; $state.moves += $this.AccessibleName; $state.move_ms += [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds(); $status.Text = "$mark played $($this.AccessibleName)"; Save }
  })
  $cells += $b
}
$status = Add Label 'Status' 16 515 600 28 'Ready'
# Target mode: the window names the next cell from a fixed seeded sequence, and judges every press on the board.
# The two read-only boxes are how a screen reader sees the text (a label exposes no value to UI Automation).
$script:tpos = 0; $script:tseq = @()
$seed = [int64]2026; $last = -1
for ($k = 0; $k -lt 20; $k++) {  # under the engine's 30-turn limit, one turn per target
  $seed = (1103515245 * $seed + 12345) % 2147483648
  $pick = [int](($seed -shr 16) % 9)
  if ($pick -eq $last) { $pick = ($pick + 1) % 9 }
  $script:tseq += $names[$pick]; $last = $pick
}
$tgt = Add TextBox 'Target' 16 420 130 26 ''; $tgt.ReadOnly = $true; $tgt.TabStop = $false
$lastTgt = Add TextBox 'Last target' 16 456 130 26 ''; $lastTgt.ReadOnly = $true; $lastTgt.TabStop = $false
# Count changes on every hit or press, so no two screens look the same to a model that checks for repeats
$count = Add TextBox 'Count' 16 488 130 24 '0'; $count.ReadOnly = $true; $count.TabStop = $false
function Show-Target { $tgt.Text = [string]$state.target; $lastTgt.Text = [string]$state.last_target; $count.Text = [string]$state.targets_hit }
function Press-Target([string]$name) {
  if ($name -eq $state.target) {
    $state.targets_hit += 1; $state.target_ms += [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    $state.last_target = $state.target; $script:tpos += 1
    $state.target = if ($script:tpos -lt $script:tseq.Count) { $script:tseq[$script:tpos] } else { 'Finished' }
    $status.Text = "Hit $name"
  } else { $state.targets_wrong += 1; $status.Text = "Wrong cell: $name" }
  Show-Target; Save
}
$startTargets = Add Button 'Start targets' 16 340 130 32 'Start targets'
$startTargets.Add_Click({
  $script:mode = 'targets'; $script:tpos = 0
  $state.targets_total = $script:tseq.Count; $state.targets_hit = 0; $state.targets_wrong = 0; $state.target_ms = @()
  $state.last_target = ''; $state.target = $script:tseq[0]; $status.Text = 'Targets: go'
  Show-Target; Save
})
# Next mode: one button that moves to a new place on every press, and says Finish after 20 presses.
$script:nseed = [int64]7
function Move-Next { $script:nseed = (1103515245 * $script:nseed + 12345) % 2147483648; $nextBtn.SetBounds(360 + [int](($script:nseed -shr 16) % 170), 300 + [int](($script:nseed -shr 4) % 140), 110, 32) }
$startNext = Add Button 'Start next' 16 380 130 32 'Start next'
$startNext.Add_Click({
  # in the middle of the targets it is one more wrong press, not the end of the game
  if ($script:mode -eq 'targets' -and $state.target -ne 'Finished') { $state.targets_wrong += 1; $status.Text = 'Wrong: that is not a cell'; Save; return }
  $script:mode = 'next'; $state.next_presses = 0; $state.next_ms = @(); $state.next_wrong = 0
  $nextBtn.Text = 'Next'; $nextBtn.AccessibleName = 'Next'; $nextBtn.Visible = $true; Move-Next; $count.Text = '0'; $status.Text = 'Next: press it'; Save
})
$nextBtn = Add Button 'Next' 360 300 110 32 'Next'; $nextBtn.Visible = $false  # it only does something in this mode
$nextBtn.Add_Click({
  if ($script:mode -ne 'next') { return }
  if ($this.AccessibleName -eq 'Finish') { $state.next_wrong += 1; $status.Text = 'Wrong: Finish is where to stop'; Save; return }
  $state.next_ms += [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds(); $state.next_presses += 1
  if ($state.next_presses -ge 20) { $this.Text = 'Finish'; $this.AccessibleName = 'Finish' } else { Move-Next }
  $count.Text = [string]$state.next_presses; $status.Text = "Next pressed $($state.next_presses) times"; Save
})
$f.KeyPreview = $true
$f.Add_KeyDown({ if ($_.KeyCode -ne 'ShiftKey' -and $_.KeyCode -ne 'ControlKey') { $state.keys = [string]$_.KeyData; Save } })
$f.Add_Shown({ $state.ready = $true; $state.hwnd = [int64]$f.Handle; Save })
[System.Windows.Forms.Application]::Run($f)
