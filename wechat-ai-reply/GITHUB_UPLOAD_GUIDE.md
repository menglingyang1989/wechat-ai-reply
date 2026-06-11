# GitHub 上传说明

这个目录是微信 AI 自动回复项目源码。

## 上传前

不要提交 `.env` 文件。里面是你自己的 DeepSeek API Key。

本项目已经提供 `.env.example`，使用时复制一份改名为 `.env`，然后填写：

```env
DEEPSEEK_API_KEY=你的 DeepSeek API Key
```

## 上传到 GitHub

```powershell
git init
git add .
git commit -m "Initial stable WeChat AI reply version"
git branch -M main
git remote add origin https://github.com/你的用户名/你的仓库名.git
git push -u origin main
```

## 本地运行

```powershell
.\setup.ps1
.\run.ps1
```

控制台地址：

```text
http://127.0.0.1:8876/
```
