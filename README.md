微信 AI 智能客服控制台
Permalink: 微信 AI 智能客服控制台
这是一个本地运行的微信自动回复软件，按照“运营控制台 + 后台机器人 + 知识库 + DeepSeek”的结构。
默认地址：
http://127.0.0.1:8876
Copy code to clipboard
已实现
Permalink: 已实现
• 本地 Web 控制台，风格接近现实操作的 CONTROL SUITE / 运营控制台
• 操作中心：启动机器人、停止机器人、环境自检、导出 CSV、备份记录
• 风控设置：仿真模式、人工接管、私聊/群聊开关、冷却时间、名单、风险关键词
• 知识库与模型：粘贴资料、导入 .txt/.md/.csv/.xlsx、DeepSeek 参数、模型测试
• 数据中心：实时事件、今日回复、今日实发、日志文件
• 自动回复链路：微信消息 -> 风控 -> 知识库检索 -> DeepSeek -> 微信回复
运行
Permalink: 运行
cd "D:\wechat ai"
.\setup.ps1
notepad .env
.\run.ps1
Copy code to clipboard
.env 里填写：
DEEPSEEK_API_KEY=你的 DeepSeek Key
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_MODEL=deepseek-chat
Copy code to clipboard
然后打开：
http://127.0.0.1:8876
Copy code to clipboard
默认是仿真模式，只生成回复和写日志，不会真的发送。确认稳定后可以在网页里关闭“仿真模式”，或用：
.\run.ps1 -Send
Copy code to clipboard
微信适配器
Permalink: 微信适配器
当前默认适配器是 wxauto：
• 需要 PC 微信已登录
• 走窗口自动化路线，不加载 WeChatFerry 的注入 DLL
• 可以避开 [WinError 4556] 应用程序控制策略已阻止此文件 这类系统拦截
• 启动机器人后不要最小化或遮挡微信太厉害，窗口自动化需要能找到微信窗口
WeChatFerry 适配器仍保留在“后台服务”里，但如果 Windows 报应用控制策略拦截，请继续使用默认的 wxauto。
文件
Permalink: 文件
• config.yaml：控制台、微信、知识库、风控、DeepSeek 配置
• .env：DeepSeek Key
• data/knowledge.txt：知识库
• data/events.jsonl：事件记录
• logs/wechat-ai-reply.log：运行日志
• VIDEO_ANALYSIS.md：视频结构分析
测试 DeepSeek
Permalink: 测试 DeepSeek
网页里进入“知识库与模型”，点“测试 DeepSeek”。
命令行也可以：
.\.venv\Scripts\python -m wechat_ai_reply --test-ai "客户问这个产品多少钱"
Copy code to clipboard
风险
Permalink: 风险
自动回复微信可能带来误发、隐私和账号风险。建议先保持仿真模式，用小范围联系人测试，再逐步打开真实发送。
