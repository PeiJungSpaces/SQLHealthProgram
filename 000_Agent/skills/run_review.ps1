$env:PYTHONUTF8 = "1"
$script = "C:\Users\user\AppData\Roaming\Claude\local-agent-mode-sessions\skills-plugin\d48c3ee1-9494-4fec-a6c6-2be70fc2024f\89459e4a-b1b5-4a82-9a35-2ca6bb2446ad\skills\skill-creator\eval-viewer\generate_review.py"
$workspace = "D:\ClaudeFile\my-agent\000_Agent\skills\mssql-health-check-workspace\iteration-1"
$benchmark = "D:\ClaudeFile\my-agent\000_Agent\skills\mssql-health-check-workspace\iteration-1\benchmark.json"
$output = "D:\ClaudeFile\my-agent\000_Agent\skills\mssql-health-check-workspace\review.html"

python -X utf8 $script $workspace --skill-name mssql-health-check --benchmark $benchmark --static $output
Write-Host "Exit code: $LASTEXITCODE"
