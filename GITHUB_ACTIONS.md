# GitHub 发布步骤

聊天中暴露的 token 不使用。请先在本机撤销该 token，然后安全登录 GitHub CLI 或 Git Credential Manager。

```powershell
cd "C:\Users\Administrator\Documents\deepseek-harness\dlna program"
git init
git branch -M main
git remote add origin https://github.com/huanyying/dlna.git
git add .
git commit -m "Add Android controller and desktop playlist API"
git push -u origin main
```

如果远端已有提交，先执行：

```powershell
git fetch origin
git pull --rebase origin main
git push -u origin main
```

推送后打开仓库的 Actions 页面，等待：
- `desktop-tests` 通过
- `android-debug` 通过
- 下载 `minidlna-controller-debug` Artifact

