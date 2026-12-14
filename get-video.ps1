param([string]$Url)
$ErrorActionPreference='Stop'
if(!$Url){$Url=Read-Host 'Dán link phim hoặc tập Motchill rồi nhấn Enter'}
if($Url.Trim() -notmatch '^https://(?:motchillne\.com|motchillzi\.im)/(?:xem-)?phim/([\w-]+)(?:[/?#].*)?$'){throw 'Link Motchill không hợp lệ'}
$slug=$Matches[1]
$film="https://motchillne.com/phim/$slug/"
$name=$slug
$dest=Join-Path $PSScriptRoot 'video.csv'
function ReadPage($address){
    Start-Sleep -Milliseconds 1100
    (Invoke-WebRequest -Uri $address -TimeoutSec 30).Content.ToString()
}
function Links($html,$pattern){
    [regex]::Matches($html,$pattern) | ForEach-Object {$_.Groups[1].Value} | Select-Object -Unique
}
function Attr($tag,$key){
    [Net.WebUtility]::HtmlDecode([regex]::Match($tag,($key+'="([^"]*)"')).Groups[1].Value)
}

if(([uri]$Url.Trim()).Host -eq 'motchillzi.im'){
    $film="https://motchillzi.im/phim/$slug"
    $pattern='href="('+[regex]::Escape($film)+'/[\w-]+-sv-\d+/?)"'
    $page=([uri]$Url.Trim()).GetLeftPart([UriPartial]::Path).TrimEnd('/')
    if($page -eq $film){$page=Links (ReadPage $film) $pattern | Select-Object -First 1}
    if(!$page){throw 'Không thấy trang xem'}
    $first=ReadPage $page
    $title=[regex]::Match($first,'(?s)<h1[^>]*>\s*<a[^>]*>(.*?)</a>').Groups[1].Value
    if($title){$name=[Net.WebUtility]::HtmlDecode($title.Trim())}
}else{
$detail=ReadPage $film
$title=[regex]::Match($detail,'(?s)<h1[^>]*>(.*?)</h1>').Groups[1].Value
if($title){$name=[Net.WebUtility]::HtmlDecode(($title -replace '<[^>]+>','').Trim())}
$pattern='href="(https://motchillne\.com/xem-phim/[\w-]+/[\w-]+/)"'
$page=Links $detail $pattern | Select-Object -First 1
if(!$page){throw 'Không thấy trang xem'}
$first=ReadPage $page
}
$prefix=$page.Substring(0,$page.TrimEnd('/').LastIndexOf('/')+1)
$list=@(Links $first $pattern | Where-Object {$_.StartsWith($prefix)})
if(!$list.Count){$list=@($page)}
$i=0
$rows=foreach($ep in $list){
    $i++; Write-Host "Trang $i/$($list.Count) $ep"
    $status='OK'
    $tags=@()
    try{
        $body=if($ep -eq $page){$first}else{ReadPage $ep}
        $tags=@([regex]::Matches($body,'(?is)<a\b[^>]*data-link="https?://[^"]+"[^>]*>.*?</a>') | Where-Object {$_.Value -match 'streaming-server'} | ForEach-Object {$_.Value})
        if(!$tags.Count){$status='Không thấy link công khai'}
    }catch{$status=$_.Exception.Message}
    if(!$tags.Count){$tags=@('')}
    foreach($tag in $tags){
        [pscustomobject]@{Phim=$name;TrangPhim=$film;Tap=$ep.TrimEnd('/').Split('/')[-1];TrangTap=$ep;Server=($tag -replace '<[^>]+>','').Trim();Loai=Attr $tag 'data-type';Video=Attr $tag 'data-link';PhuDe=Attr $tag 'data-subtitle';TrangThai=$status}
    }
}

$failed=@($rows | Where-Object {!$_.Video})
if($failed.Count -eq $list.Count){throw 'Không lấy được video. Giữ nguyên CSV cũ.'}
$tmp="$dest.$PID.tmp"
try{
    $rows | Export-Csv $tmp -Encoding utf8BOM
    if(Test-Path $dest){[IO.File]::Replace($tmp,$dest,"$dest.$(Get-Date -Format yyyyMMdd-HHmmss-fff).bak")}
    else{[IO.File]::Move($tmp,$dest)}
}finally{if(Test-Path $tmp){Remove-Item -LiteralPath $tmp}}
$count=@($list | ForEach-Object { $_ -replace "-sv-\d+/?$","/" } | Sort-Object -Unique).Count
Write-Host "Đã lưu $count tập từ $($list.Count) trang vào $dest. Số trang thiếu link $($failed.Count)"



& "$PSScriptRoot/sync-player.ps1"
