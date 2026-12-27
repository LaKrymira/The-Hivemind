# The Hivemind for Windows · Runtime components

Both Windows editions use the following components.

- CPython 3.14.11 for Windows x64, provided by the Python Software Foundation. See `Python/LICENSE.txt` and the [official distribution](https://www.python.org/downloads/release/python-31411/).
- .NET 10 runtime and Windows Desktop runtime, provided by Microsoft and contributors. The self-contained package includes both runtimes and their notices in `Licenses`. The framework-dependent package uses the [.NET 10 Desktop Runtime for Windows x64](https://dotnet.microsoft.com/download/dotnet/10.0) installed on the computer. See the [.NET runtime](https://github.com/dotnet/runtime) and [WinForms](https://github.com/dotnet/winforms) projects.
- Microsoft.Web.WebView2 1.0.4402.50 SDK loader and assemblies, provided by Microsoft. See `Licenses/WebView2-LICENSE.txt` and `Licenses/WebView2-NOTICE.txt`. The separate Edge WebView2 Evergreen Runtime is installed by the system or user.

Agent clients, Git for Windows, Node.js, model weights and third-party inference services are configured separately by the user.
