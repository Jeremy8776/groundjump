# The Groundjump test window: a pretend mail and board-game app. It sends nothing anywhere.
# Every change is written to the state file, so tests check what really happened in the app.
param([Parameter(Mandatory)][string]$StateFile, [switch]$Background)
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms -TypeDefinition @'
using System.Windows.Forms;
public class QuietForm : Form { public bool Quiet; protected override bool ShowWithoutActivation { get { return Quiet; } } }
'@
[System.Windows.Forms.Application]::EnableVisualStyles()
$state = [ordered]@{ ready = $false; to = ''; subject = ''; body = ''; password = ''; urgent = $false; folder = ''; sent = @(); deleted = 0; moves = @(); games = 0; scroll = 0; keys = '' }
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
$new.Add_Click({ & $clear; $state.games += 1; $state.moves = @(); $status.Text = 'New game: X to move'; Save })
$names = 'Top left', 'Top centre', 'Top right', 'Middle left', 'Centre', 'Middle right', 'Bottom left', 'Bottom centre', 'Bottom right'
for ($i = 0; $i -lt 9; $i++) {
  $b = Add Button $names[$i] (150 + 64 * ($i % 3)) (300 + 64 * [math]::Floor($i / 3)) 60 60 '-'
  $b.Add_Click({ if ($this.Text -eq '-') { $mark = if ($state.moves.Count % 2) { 'O' } else { 'X' }; $this.Text = $mark; $state.moves += $this.AccessibleName; $status.Text = "$mark played $($this.AccessibleName)"; Save } })
  $cells += $b
}
$status = Add Label 'Status' 16 515 600 28 'Ready'
$f.KeyPreview = $true
$f.Add_KeyDown({ if ($_.KeyCode -ne 'ShiftKey' -and $_.KeyCode -ne 'ControlKey') { $state.keys = [string]$_.KeyData; Save } })
$f.Add_Shown({ $state.ready = $true; $state.hwnd = [int64]$f.Handle; Save })
[System.Windows.Forms.Application]::Run($f)
