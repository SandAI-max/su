# 启动全部服务：MySQL + ChromaDB + 指标采集 + 开发服务器
# 用法：以管理员身份运行 PowerShell，执行 .\start.ps1

Write-Host "=== 启动 MySQL + ChromaDB ===" -ForegroundColor Cyan
docker compose up -d chroma mysql

Write-Host "=== 启动指标采集后台 ===" -ForegroundColor Cyan
$collectorJob = Start-Job -ScriptBlock {
    Set-Location -LiteralPath $using:PWD
    python -W ignore scripts/collect_metrics.py
}
Write-Host "指标采集已在后台运行 (Job ID: $($collectorJob.Id))" -ForegroundColor Green

Write-Host "=== 启动开发服务器 ===" -ForegroundColor Cyan
python -m uvicorn app.main:app --reload --port 8000

# 服务器关闭后，自动停止采集
Write-Host "=== 停止指标采集 ===" -ForegroundColor Cyan
Stop-Job -Id $collectorJob.Id
Remove-Job -Id $collectorJob.Id
