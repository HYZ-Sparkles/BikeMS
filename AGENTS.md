# BikeMS
## 个人规范
- 项目介绍：./README.md。功能严格参照该文件。**不准修改该文件，只可以给出修改建议。**
- 前后端代码中各有 README.md 记录代码的概要和复用方法。注意代码最大复用方法。
- 可以从 helper/ 中的成熟开源项目中学习优秀代码思路
- 后端代码使用uv管理Python环境，时刻注意运行都是 "uv run ..."
- 阶段性git commit，但是git push 由我自行决定

## Agent skills

### Issue tracker

issue 与 spec 存在本仓库 `.scratch/<feature>/` 下的 markdown 文件里（本地 markdown tracker；本仓库无 remote）。见 `docs/agents/issue-tracker.md`。

### Domain docs

single-context：仓库根一个 `CONTEXT.md` + `docs/adr/`。见 `docs/agents/domain.md`。
