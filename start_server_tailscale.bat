@echo off
rem Start the SD-80 Control API + MCP server reachable from other machines
rem (Tailscale / LAN). REST: http://<this-pc>:8760  MCP: /mcp
rem
rem A shared token is required: set SD80_MCP_TOKEN before running this file
rem (or edit the line below), and send "Authorization: Bearer <token>" from
rem every client. See docs\REMOTE_SETUP.md.
rem set SD80_MCP_TOKEN=change-me-to-a-long-random-string
cd /d %~dp0
if "%SD80_MCP_TOKEN%"=="" (
  echo SD80_MCP_TOKEN is not set - refusing to listen on the network without a token.
  echo   set SD80_MCP_TOKEN=^<a long random string^>
  echo   start_server_tailscale.bat
  pause
  exit /b 1
)
if "%SD80_MCP_TOKEN%"=="change-me-to-a-long-random-string" (
  echo Replace the example token with your own long random string.
  pause
  exit /b 1
)
py -m sd80ctl serve --host 0.0.0.0 --port 8760
