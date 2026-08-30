# weekly_push.ps1 - push clipping project to GitHub private repo
# Schedule via Windows Task Scheduler weekly
Set-Location $PSScriptRoot\..
$date = Get-Date -Format "yyyy-MM-dd HH:mm"
git add .
git status -s
$has_changes = (git status -s) -ne ""
if ($has_changes) {
    git commit -m "weekly backup $date"
    git push origin main
    Write-Host "Pushed at $date"
} else {
    Write-Host "No changes to push at $date"
}
