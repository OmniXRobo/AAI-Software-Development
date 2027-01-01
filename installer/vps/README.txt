AAI SOFTWARE DEVELOPMENT {version} - COMPLETE SETUP FOR AN EMPTY WINDOWS SERVER (VPS)
==============================================================================

WHAT THE SERVER NEEDS
  Windows Server 2019, 2022 or 2025 (64-bit), or Windows 10 or 11. Internet during the setup.
  Memory: 32 GB is recommended. 16 GB works for small tasks. Below 8 GB the AI cannot run.
  Free disk: 35 GB or more. Keep 100 GB if you will build several applications.

INSTALL
  1. Connect to the server with Remote Desktop.
  2. Copy this ZIP to the server, or download it in the browser of the server.
  3. Right-click the ZIP, choose "Extract All", and open the unpacked folder.
  4. Double-click SETUP_VPS.cmd. If Windows warns about an unknown publisher, choose "More info", then "Run anyway".
  5. Choose the name and the password of the AAI administrator when it asks (at least 12 characters, with letters,
     digits and a symbol). Write them down.
  6. Wait for SUCCESS. The AI model is the longest part, because it is several GB.

WHAT IT INSTALLS
  AAI {version}, Java 17, Maven, Node.js, .NET SDK, the packages for ASP.NET Core and React applications, Git,
  the debuggers for .NET and PHP, Ollama (AI engine) and one AI model that fits the memory:
    22 GB or more: gpt-oss:20b     12 to 21 GB: qwen2.5-coder:7b     7 to 11 GB: qwen2.5-coder:3b
  Most of the memory must also be free (15, 8 or 4 GB). If other programs use it, AAI is installed without a model.
  Do not use a server that runs something important, such as trading programs: the AI takes all processors while it works.
  Another model: open a command window in this folder and run  SETUP_VPS.cmd -Model NAME
  Not included: PHP and Composer, SQL Server.

AFTERWARDS
  AAI opens at http://127.0.0.1:8790 in the browser OF THE SERVER. It cannot be reached from the internet, on purpose.
  Use it through Remote Desktop.
  Close the Remote Desktop window with X to leave AAI working. "Sign out" stops it.
  After a restart of the server, sign in once; AAI and Ollama then start by themselves.

IF SOMETHING FAILS
  Start SETUP_VPS.cmd again. It keeps what is there and goes on. The log is AAI_vps_setup.log in the folder %TEMP%.
