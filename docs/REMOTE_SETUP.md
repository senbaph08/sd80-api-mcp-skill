# 別のPC(Mac など)から SD-80 を使う

SD-80 は USB でつながった PC(以下「サーバーPC」)からしか鳴らせません。別の PC の
LLM クライアントからは、サーバーPC で動く SD-80 Control API に **ネットワーク越しに
MCP / REST で接続** します(音はサーバーPC側の SD-80 から出ます)。

インターネットに直接公開せず、[Tailscale](https://tailscale.com/) などのプライベート
ネットワークか、信頼できる LAN の中だけで使ってください。

## 1. サーバーPC側

1. 共有トークンを決める(推測されにくい長い文字列)。
2. 環境変数 `SD80_MCP_TOKEN` にそのトークンを設定して `start_server_tailscale.bat` を実行
   (0.0.0.0:8760 で待ち受け)。トークン未設定では起動しません。

   ```bat
   set SD80_MCP_TOKEN=<トークン>
   start_server_tailscale.bat
   ```

3. 初回は Windows ファイアウォールの許可ダイアログで「許可」。
4. サーバーPCのアドレス(Tailscale なら `tailscale ip -4` で表示される `100.x.y.z`)を控える。

起動時に SD-80 のポートを自動検出し、Native mode で初期化まで済みます。

## 2. クライアント側で疎通確認

```bash
curl http://<サーバーのIP>:8760/health
# → {"status":"ok", ..., "midi_connected":true, ...} が出ればOK
```

`/health` だけはトークンなしで応答します。繋がらない場合:

- サーバーPCでサーバーが起動しているか
- 両PCが同じネットワークにいるか(Tailscale なら両方で `tailscale status`)
- サーバーPCのファイアウォールで Python の受信が許可されているか

## 3. MCP サーバーとして登録

Claude Code:

```bash
claude mcp add --transport http sd80 http://<サーバーのIP>:8760/mcp \
  --header "Authorization: Bearer <トークン>"
```

設定ファイルに書く MCP クライアントの例:

```json
{
  "mcpServers": {
    "sd80": {
      "type": "http",
      "url": "http://<サーバーのIP>:8760/mcp",
      "headers": {"Authorization": "Bearer <トークン>"}
    }
  }
}
```

HTTP 接続に対応していないクライアント(stdio のみ)は `mcp-remote` 経由で:

```json
{
  "mcpServers": {
    "sd80": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://<サーバーのIP>:8760/mcp",
               "--header", "Authorization: Bearer <トークン>"]
    }
  }
}
```

## 4. Skill を入れる(Claude Code など)

リポジトリの `.claude/skills/sd80/` フォルダを、クライアントPCの `~/.claude/skills/` に
コピーします。音色選び・記法・編曲の手順書と、MCP なしでも同じツールを呼べる
スクリプトが入っています。接続先とトークンは環境変数で渡します。

```bash
mkdir -p ~/.claude/skills
cp -R .claude/skills/sd80 ~/.claude/skills/
export SD80_URL=http://<サーバーのIP>:8760
export SD80_MCP_TOKEN=<トークン>
python3 ~/.claude/skills/sd80/scripts/sd80.py health
```

環境変数の代わりに `~/.claude/skills/sd80/scripts/config.json` に
`{"url": "http://<サーバーのIP>:8760", "token": "<トークン>"}` と書いても構いません。

## 5. REST で直接叩く場合

```bash
curl -X POST http://<サーバーのIP>:8760/tools/search_instruments \
     -H 'Content-Type: application/json' -H 'Authorization: Bearer <トークン>' \
     -d '{"query":"tenor sax","role":"solo"}'
curl -X POST http://<サーバーのIP>:8760/tools/play_notes \
     -H 'Content-Type: application/json' -H 'Authorization: Bearer <トークン>' \
     -d '{"channel":1,"instrument_id":"sol-001-00","notes":"C4:1 E4:1 G4:2"}'
```

使い方は [LLM_API_GUIDE.md](LLM_API_GUIDE.md)、全エンドポイントは
`http://<サーバーのIP>:8760/docs`(Swagger UI)。
