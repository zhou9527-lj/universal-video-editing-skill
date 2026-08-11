# Agent 开发约束

开始工作前完整阅读 `knowledge-base/00-Agent接管入口.md` 和最新一条 `knowledge-base/变更日志/`。

核心规则：

1. 只修改当前任务必需内容，不重构无关代码。
2. 支持 Python 3.9+，核心运行时只依赖标准库、FFmpeg 和 ffprobe。
3. 永不把密钥、Token、用户媒体或渲染产物提交到 Git。
4. 永不修改源素材；测试只操作临时目录。
5. 功能、修复、架构或发布变更必须同步：
   - 新增或更新 `knowledge-base/变更日志/*.md`；
   - 更新 `knowledge-base/00-Agent接管入口.md` 的状态和 `updated`；
   - 记录变更内容、原因、影响文件、验证、遗留问题、下一步。
6. 提交前运行：
   - `python -m unittest discover -s tests -v`
   - `python scripts/check_change_log.py`
   - Skill Creator 的 `quick_validate.py`（环境中可用时）
7. 修改渲染器后必须运行 FFmpeg 端到端测试；修改安装器后至少运行 `--dry-run` 测试。
