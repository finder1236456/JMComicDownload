param([long]$WindowHandle, [string]$Scenario)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$window = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]$WindowHandle)
function Find-TaskControl([string]$label) {
    $condition = New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::NameProperty,$label)
    for ($i=0; $i -lt 120; $i++) {
        $control = $window.FindFirst([Windows.Automation.TreeScope]::Descendants,$condition)
        if ($control -and $control.Current.IsEnabled) {return $control}
        Start-Sleep -Milliseconds 100
    }
    $controls = $window.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
    throw "$label missing. Controls $($controls | ForEach-Object { $_.Current.Name })"
}
function Invoke-TaskButton([string]$label) {
    $button = Find-TaskControl $label
    $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
    Start-Sleep -Milliseconds 180
}
function Confirm-RecordOnly {
    $box=Find-TaskControl '同时删除本地文件'
    $toggle=$box.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern)
    if ($toggle.Current.ToggleState -ne [Windows.Automation.ToggleState]::Off) {throw 'Unexpected default'}
    Invoke-TaskButton '仅删除记录'
}
if ($Scenario -eq 'Covers') {
    $null=Find-TaskControl '引擎就绪'
    Invoke-TaskButton '显示封面'
    $null=Find-TaskControl '隐藏封面'
    return
}
if ($Scenario -eq 'HideCovers') {
    Invoke-TaskButton '隐藏封面'
    $null=Find-TaskControl '显示封面'
    return
}
if ($Scenario -eq 'Reconnect') {
    Invoke-TaskButton '重新连接'
    $null=Find-TaskControl '引擎就绪'
    return
}
if ($Scenario -eq 'Dialogs') {
    for ($i=0; $i -lt 30; $i++) {
        Invoke-TaskButton '新建下载'
        Invoke-TaskButton '取消'
    }
    return
}
if ($Scenario -eq 'Tray') {
    Invoke-TaskButton '设置中心'
    Invoke-TaskButton '系统与缓存'
    $box=Find-TaskControl '关闭窗口时最小化到系统托盘'
    $toggle=$box.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern)
    $before=$toggle.Current.ToggleState
    $toggle.Toggle()
    for ($i=0; $i -lt 50 -and $toggle.Current.ToggleState -eq $before; $i++) {
        Start-Sleep -Milliseconds 100
    }
    if ($toggle.Current.ToggleState -eq $before) {throw 'Tray checkbox did not change'}
    Invoke-TaskButton '保存设置'
    $null=Find-TaskControl '设置已保存'
    return
}
Invoke-TaskButton '详情'
Invoke-TaskButton '删除'
$box=Find-TaskControl '同时删除本地文件'
$box.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Toggle()
$null=Find-TaskControl 'JM102.zip'
$null=Find-TaskControl '删除记录及本地文件'
Invoke-TaskButton '取消'
# Reopening a preview must reset the single local-file choice.
Invoke-TaskButton '详情'
Invoke-TaskButton '删除'
$box=Find-TaskControl '同时删除本地文件'
if ($box.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Current.ToggleState -ne [Windows.Automation.ToggleState]::Off) {throw 'Unexpected selection'}
$box.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Toggle()
$null=Find-TaskControl 'JM102.zip'
Invoke-TaskButton '删除记录及本地文件'
$null=Find-TaskControl '已删除 1 条记录及对应的本地文件'
Invoke-TaskButton '详情'
Invoke-TaskButton '删除'
Confirm-RecordOnly
$all=Find-TaskControl '选择本页'
$all.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Toggle()
Invoke-TaskButton '批量删除'
Confirm-RecordOnly
$null=Find-TaskControl '当前分类暂无任务'
