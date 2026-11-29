# 评分维度对照（RUBRIC）

本题按五个维度评分（另加 GitHub 公开链接 5 分）。下表说明本 Skill 在每一维度提供了
什么、证据在哪里。

| 维度 | 分值 | 本 Skill 提供 | 证据位置 |
| --- | ---: | --- | --- |
| 实际效果 | 40 | 完整润色文本 + **逐句**修改记录；数字/单位/引用/图表/否定/限定强度检查；术语与缩写一致性；页码/段落/句子级证据 | `result.json` 的 `polished_text`、`sentence_changes`、`qc`、`fact_map`；`sentence_changes.md` |
| 使用增益 | 25 | 同一输入上的基线 vs Skill 对照：数字、单位、引用、限定强度、术语保留率与加权分；可重复运行 | `comparison.json`、`comparison.md`；`scripts/compare.py` |
| 创新增益 | 15 | 限定强度守恒检查；术语表驱动全篇回扫；缩写首次出现检查；逐句最小编辑；LaTeX/Markdown 保护；改写 + 审校双通道 | `scripts/hedge.py`、`scripts/terms.py`、`scripts/polish.py`、`templates/style_guide.md` |
| 可靠体验 | 10 | 支持 txt/md/docx/PDF；异常与部分结果明确标注；混排、术语冲突、受保护片段、超长输入有处置路径；可重复运行 | `scripts/extract.py`、`polish.py` 的 `qc` 与 `uncertainty`；`README.md` 的限制说明 |
| 生态贡献 | 10 | SKILL/README/RUBRIC/风格指南/术语表/示例/回归测试；脚本可被他人直接复用 | `SKILL.md`、`README.md`、`RUBRIC.md`、`templates/`、`tests/`、`examples/` |
| GitHub 公开链接 | +5 | 未在本包内声明；如提供公开仓库，可在 `GITHUB_URL.txt` 第一行写链接 | — |

## 自检清单

1. `result.json` 是否包含 `case_id`、`status`、`polished_text`、`sentence_changes`、`qc`？
2. 每条 sentence change 是否有 `sid`、`original`、`revised`、`change_type`、`risk`、`reason`？
3. 数字、单位、引用、图表指向是否与原文一致？
4. 限定强度是否守恒？被改动的项是否进入 `human_review`？
5. 锁定术语是否全篇一致？缩写是否首次定义？
6. LaTeX/Markdown 片段是否原样保留？
7. 不确定项是否明确标注，而不是被静默改写？
8. 是否有可复现的最小示例与回归测试？

## 说明

- 机器检查只能覆盖“可机械比对”的偏差；语义层面的“是否更地道”仍需评审。
- 对照指标是示例性、可复现的检查，不是正式排行榜分数；正式对照由平台生成。
- 示例输出均标注为示例，不作为正式案例答案。
