$csvPath=Join-Path $PSScriptRoot 'video.csv'
$json=ConvertTo-Json -InputObject @(Import-Csv $csvPath) -Compress -EscapeHandling EscapeHtml
Set-Content -LiteralPath (Join-Path $PSScriptRoot 'player/episodes.js') -Value "window.savedEpisodes=$json;" -Encoding utf8
