# 직전 커맨드의 결과를 보존하고 현재 경로와 Git 정보를 두 줄 프롬프트로 반환한다.
function global:prompt {
    $succeeded = $?
    $previousExit = $global:LASTEXITCODE
    $esc = [char]27
    $info = "`n${esc}[1;33m$($PWD.Path)${esc}[0m"
    if ($PWD.Provider.Name -eq 'FileSystem' -and (Get-Command git -CommandType Application -ErrorAction SilentlyContinue)) {
        $branch = git symbolic-ref --short -q HEAD 2>$null
        if (-not $branch) { $branch = git rev-parse --short HEAD 2>$null }
        if ($branch) { $info += " ${esc}[36m$branch${esc}[0m" }
        $global:LASTEXITCODE = $previousExit
    }
    if (-not $succeeded) {
        $code = if ($previousExit) { $previousExit } else { 1 }
        $info += " ${esc}[31mexit:$code${esc}[0m"
    }
    return "$info`n$([char]0x203a) "
}
