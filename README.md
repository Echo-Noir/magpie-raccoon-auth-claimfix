# magpie 小浣熊每日积分自动领取插件（claimfix）

基于 [@magpie-community/opencode-raccoon-auth](https://github.com/magpie-community/plugins) 0.1.34（MIT）的修改版，为 **magpie** 的小浣熊（商汤小浣熊 / xiaohuanxiong.com）provider 插件补上**每日积分自动领取**。

## 为什么需要这个修改

2026-12-09 起，小浣熊的每日积分改为 `daily_point_claim` 手动领取流程，并带阿里云验证码 V2 人机验证：

- 原版 magpie 插件在 `setting_info` 读到 `status: "claimable"` 时，只返回 `action_required` / `captcha` 文案，让用户自己去网页点「每日积分领取」；
- 它不会调用领取接口，而且 `action_required` 后 magpie 可能把 `plugin:raccoon` 记入 `checkinAllOffBy`，自动签到随之停掉。

## 工作原理

流程参考 Agent2API `wasm-raccoon` v0.1.5+（`wasm/raccoon/src/checkin.rs`、`verification.rs`）：

1. `GET /api/web/points/v2/bills?paging.limit=100&type=all`：账单里已有北京时间今日的 `daily_grant` → 直接 `done`。
2. `GET /api/web/office/v3/setting_info`（组织账号走 `/api/web/org/user/office/v1/setting_info`）读取 `daily_point_claim`。
3. `enabled === true && status === "claimable"` 时，由 Playwright 无头 Chromium 打开 `https://www.xiaohuanxiong.com/work`（带该账号的 `raccoon_token` cookie），点击页面自带的「领取积分」按钮。
4. 小浣熊网页官方代码自己调用 `POST /api/web/points/v2/daily-claim/prepare`，并运行官方阿里云验证码 V2 组件（`SceneId=1pkmy0x3`、`prefix=hk1r5l`、`region=cn`）。
5. 无痕验证首轮返回 `1000201`（`captcha_invalid`）后，组件弹出「请按住滑块，拖动到最右边」。助手按拟人轨迹把滑块**拖满整条轨道**（位移 = 容器宽 − 滑块宽，通常 280px），官方组件拿到新的 `captcha_param` 后自动提交 `POST /api/web/points/v2/daily-claim`。
6. `code=0` + `data.status="claimed"` + `data.granted_points=300` 即成功；`1000204` 表示今日已领；`1000205` 表示处理中。最后回查账单中的今日 `daily_grant` 对账，不轻信弹窗。

说明：为什么用官网自己的「领取积分」按钮而不是自己注入 SDK？实测对风控较严的账号，自己注入同一份 `AliyunCaptcha.js` 自建控件会在滑块阶段反复被判「验证失败，请刷新」；直接驱动官网自带按钮和官方组件可以通过，且无需自己处理 `prepare` 的 `claim_token`。助手在「验证失败」时会点刷新重试，总预算约 38 秒，避免触发 magpie 的签到超时。

## 文件

- `index.mjs` — 已打补丁的 magpie/OpenCode 插件：`performCheckIn` 在 `claimable` 时通过 `spawnSync` 调用助手（token 经 stdin 传递，不过命令行参数）。
- `raccoon_daily_claim.py` — 自动领取助手（Playwright + 官方阿里云验证码组件、滑块自动拖动、账单对账）。
- `opencode.mjs` / `opencode2.mjs` / `package.json` — 原插件文件（package 元数据已标注 claimfix 版本并包含助手）。
- `README.upstream.md` — 上游原版插件 README。

## 环境要求

- magpie（自带 Node/Bun 插件宿主）以及原版小浣熊插件已有的登录态（`plugin-auth.json` 中 `raccoon` / `raccoon#...` 账号）。
- Python 3.10+（Windows 下 `python` 在 PATH 中，或用环境变量 `RACCOON_CLAIM_PYTHON` 指定解释器路径）。
- Python 依赖：`pip install -r requirements.txt`（Playwright），并安装一次 Chromium：`python -m playwright install chromium`。

## 安装

1. 把本仓库克隆或复制到 magpie 的本地插件目录，例如：

   - Windows：`C:\Users\<你>\.config\magpie\local-plugins\opencode-raccoon-auth-claimfix`
   - macOS/Linux：`~/.config/magpie/local-plugins/opencode-raccoon-auth-claimfix`

2. 将助手脚本复制到配置目录（推荐；不复制也行，插件会回退使用插件同目录下的 `raccoon_daily_claim.py`）：

   `~/.config/magpie/raccoon-claim/raccoon_daily_claim.py`

3. 编辑 `~/.config/magpie/plugins.json`，把小浣熊插件的 `spec` 从 npm 版本改为本地 fork 的路径（保留其他插件项）：

   ```json
   {
     "spec": "C:\\Users\\<你>\\.config\\magpie\\local-plugins\\opencode-raccoon-auth-claimfix"
   }
   ```

   macOS/Linux 示例：`{"spec": "/home/<你>/.config/magpie/local-plugins/opencode-raccoon-auth-claimfix"}`。

4. 检查 `~/.config/magpie/settings.json`：`pluginCheckins.raccoon` 为 `true`；如 `checkinAllOffBy` 中有 `"plugin:raccoon"` 请移除（否则自动签到仍被关着）。

5. 重启 magpie（或等插件宿主重载），确认日志/为插件列表里小浣熊已由本地路径提供。

## 使用与排查

- 等 magpie 下一次定时签到，或在 magpie 的小浣熊页点「立即签到」。
- 也可以手动执行助手（会读取 `~/.config/magpie/plugin-auth.json` 里的 `raccoon` 账号；多账号由插件按账号传 token）：

  ```bash
  python raccoon_daily_claim.py
  ```

  输出一行 JSON，例如：`{"ok": true, "outcome": "claimed", "credit": 300, ...}`；今日已领则 `outcome: "done"`；验证码未过则 `outcome: "captcha"`（插件会退回手动提示，不会误报成功）。

- 助手日志：`~/.config/magpie/raccoon-claim.log`（JSON 行，含 outcome/code/credit/elapsed_ms）。
- 可选环境变量：`RACCOON_CLAIM_PYTHON`（Python 解释器）、`RACCOON_CLAIM_HELPER`（助手脚本路径）。

## 已验证行为

- 今日账单已有 `daily_grant` → 助手直接返回 `done`，不会重复领取。
- 未领取日：官方网页流程 `prepare` → 无痕 `1000201` → 自动拖满滑块 → `daily-claim` 返回 `code:0, status:"claimed", granted_points:300` → 账单出现今日 `daily_grant +300`、余额增加。
- 已验证多个账号：插件按账号分别传入自己的 token，互不干扰。

## 注意

- 该插件依赖小浣熊网页结构、`daily_point_claim` 接口和阿里云 V2 验证码场景（`SceneId=1pkmy0x3` / `prefix=hk1r5l`）。官方改版或风控升级后可能需要适配；失败时不会破坏原插件的登录、用量查询和手动领取提示。
- 本仓库不含任何账号、Cookie 或 Token。所有凭据均在运行时从本机 magpie 的 `plugin-auth.json` 读取，token 仅通过 stdin 传给同一台机器上的助手进程。
- 本项目基于 magpie-community 的 `opencode-raccoon-auth`（MIT License）修改，仅供个人学习与自用。
