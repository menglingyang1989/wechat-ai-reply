微信 AI 自动回复软件使用说明

一、下次自己使用
1. 先登录电脑微信，并保持微信主窗口不要最小化。
2. 双击 start.bat。
3. 浏览器会打开 http://127.0.0.1:8876/
4. 页面显示“运行中 / 真实发送”后，就可以开始自动回复。

二、第一次安装
1. 电脑需要能运行 Python 3.11 或更高版本。
2. 双击 start.bat 会自动创建 .venv 并安装依赖。
3. 如果弹出 .env，请填写自己的 DeepSeek API Key：
   DEEPSEEK_API_KEY=你的 DeepSeek Key
4. 保存 .env 后，再双击 start.bat。

三、发给朋友使用
1. 不要直接把你自己的整个文件夹发给朋友，因为里面可能有你的 .env 密钥和运行日志。
2. 在本目录运行 package-for-friend.ps1，会生成：
   dist\wechat-ai-reply-share.zip
3. 把这个 zip 发给朋友。
4. 朋友解压后，填写自己的 .env，再双击 start.bat。

四、注意事项
1. 每个人都应该使用自己的 DeepSeek API Key。
2. 电脑微信需要已经登录。
3. 微信窗口不要最小化，也不要被完全遮住。
4. 自动回复有误发风险，正式使用前建议先用小号或熟人测试。
