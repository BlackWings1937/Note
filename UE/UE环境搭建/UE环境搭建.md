# UE环境搭建

### UBT 日志
日志目录:
C:\Users\77485\AppData\Local\UnrealBuildTool

日志解决的问题:

1. UeEditor 崩溃
2. 新项目启动编译报错

常见关键字-问题:
1. MSVC(微软编译器)版本过时:Visual Studio compiler version 14.38.33143 is not a preferred version. Please use the latest preferred version 14.50.35717


>安装 14.50 或更新的 MSVC 工具链：
打开 Visual Studio Installer，把你那个 VS 2022 Preview 更新到最新（或者改用最新的 VS 2022 正式版 / VS 2026）。
点 修改 → 单个组件，搜索 MSVC，勾选最新的 MSVC v143 C++ x64/x86 生成工具（14.50.x 或更新，例如 14.51.x 也可以）。
装完后重新打开项目编译即可，不需要改任何项目代码，也不用删 Intermediate。
如果装好后 UBT 仍然选旧的 14.38，可以在编译前强制指定（版本号按你实际安装的填）：
set UnrealBuildTool_WindowsPlatform__CompilerVersion=14.50.35717
>
