# astrbot_plugin_vikunja — Vikunja 看板联动

通过自然语言将任务自动同步到 [Vikunja](https://vikunja.io/) 任务看板，支持 LLM Function Calling。

## 功能

- ✅ **创建任务**：聊天即可创建 Vikunja 待办任务（`/todo <标题> [描述]`）
- 📋 **查询任务**：查看指定项目下的未完成任务列表（`/tasks [项目ID]`）
- ✔️ **标记完成**：将任务标记为已完成（`/done <任务ID>`）
- 🤖 **LLM Function Calling**：大模型自动理解用户意图，隐式调用上述功能

## 安装

1. 将本插件目录复制到 AstrBot 的 `data/plugins/` 下：

```text
AstrBot/
└── data/
    └── plugins/
        └── astrbot_plugin_vikunja/
            ├── __init__.py
            ├── main.py
            ├── metadata.yaml
            ├── _conf_schema.json
            └── requirements.txt
```

2. 进入 AstrBot WebUI 管理面板（默认 `http://localhost:6185`）
3. 左侧点击 **插件管理**
4. 找到 `astrbot_plugin_vikunja` 插件，点击 **启用** 或 **重载**

## 配置

在 WebUI 的插件配置页填写以下信息：

| 配置项 | 说明 | 默认值 |
|---|---|---|
| `vikunja_api_url` | Vikunja API 基地址 | `http://localhost:8080/api/v1` |
| `vikunja_api_token` | API 访问令牌（必填） | 空 |
| `default_project_id` | 默认项目 ID | `1` |

### 获取 API Token

1. 登录 Vikunja Web 界面
2. 点击右上角用户头像 → **设置**
3. 进入 **API 令牌** 页面，生成一个新令牌
4. 复制令牌并填入插件配置

## 使用方法

### 指令

| 指令 | 说明 | 示例 |
|---|---|---|
| `/todo <标题> [描述]` | 创建新任务 | `/todo 完成RS485测试 明天下午前完成` |
| `/tasks [项目ID]` | 查询任务列表 | `/tasks` 或 `/tasks 2` |
| `/done <任务ID>` | 标记完成 | `/done 42` |

### LLM 自然语言交互

配置好大模型后，直接在聊天中发送：

```
@机器人 帮我记个待办，明天下午完成 RS485 驱动的测试
```

大模型会自动解析意图并调用 `create_task` 工具，无需手动输入指令。

## 依赖

- `requests` — HTTP 客户端（AstrBot 通常已内置）

## 开发

```bash
# 克隆到插件目录后，直接可用
```

## 许可证

MIT