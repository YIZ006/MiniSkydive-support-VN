$ErrorActionPreference = 'Stop'
Push-Location "$PSScriptRoot\..\.."
try {
  .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --log-level ERROR --onefile --console --paths src --name miniskydive-mcp --distpath plugin/deepseek/bin --workpath build/dsh --specpath build/dsh plugin/deepseek/server.py
  if ($LASTEXITCODE) { throw 'MCP build failed' }
  New-Item -ItemType Directory -Force dist | Out-Null
  npm.cmd pack --ignore-scripts --pack-destination dist
  if ($LASTEXITCODE) { throw 'npm pack failed' }
} finally { Pop-Location }
