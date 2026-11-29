# 学术语言润色（逐句可追溯 · 限定强度守恒）

本作品是赛题 **写作02｜学术语言润色**（`product-arena-02-7051d92d`）的参赛 Skill。

它把一篇英文学术稿件逐段、逐句校对，并输出：

- 可编辑的润色后稿件；
- **逐句**修改记录：原文 / 改文 / 修改类型 / 风险等级 / 理由；
- 事实保护：数字、单位、引用、图表指向、否定与**限定强度**不被改动；
- 术语全篇一致 + 缩写首次出现定义检查；
- LaTeX / Markdown 片段保护；
- 基线与 Skill 的对照指标（可选）；
- 每段可回溯到页码、段落 `pid` 与句子 `sid`。

## 目录

```
SKILL.md                         Skill 本体
README.md                        本说明
RUBRIC.md                        评分维度与本 Skill 的对应关系
templates/glossary_seed.csv      通用学术术语种子表
templates/style_guide.md         目标文体与最小编辑规则
scripts/extract.py               文本抽取与段落切分
scripts/glossary.py              术语抽取 / 术语锁定
scripts/terms.py                 全篇术语、缩写、混排审计
scripts/hedge.py                 限定强度词典与比较
scripts/polish.py                逐句 diff + 事实/限定强度/LaTeX 保护检查
scripts/check.py                 数字/单位/引用/否定共享函数
scripts/compare.py               基线 vs Skill 对照指标
scripts/assemble_polish.py       生成 result.json / polished.md / sentence_changes.md
tests/run_tests.py               示例回归测试
examples/                        最小示例（示例输出已标注）
```

## 运行方式

```sh
python3 scripts/extract.py --case /input/case.json --work /app/work
python3 scripts/glossary.py --work /app/work --seed templates/glossary_seed.csv
python3 scripts/terms.py --work /app/work
# Agent 按 work/paragraphs.jsonl 写 work/polished.jsonl
python3 scripts/polish.py --work /app/work
python3 scripts/compare.py --work /app/work          # 可选，需要 work/baseline.jsonl
python3 scripts/assemble_polish.py --case /input/case.json --work /app/work --out /app/output
```

## 输入要求

- `case.json` 中应能找到一个或多个输入文件路径（PDF / txt / md / docx）。
- 术语表格式：`term_en,term_zh,count,pids,pages,locked,notes`。润色任务里 `term_zh`
  填**锁定的英文写法**（例如 `compound X`），`locked=1` 表示全篇必须保持该形式。
- 基线对照：`work/baseline.jsonl`，每行 `{"pid":"...","revised":"..."}`；没有则只报告 Skill 指标。
- 扫描件无文字层时，脚本报告 `partial` 和受影响页码，不编造正文。

## 输出约定

- `result.json` 至少包含：`case_id`、`status`、`polished_text`、`polished_paragraphs`、
  `sentence_changes`、`changes`、`hedge_report`、`term_report`、`comparison`、
  `fact_map`、`glossary`、`qc`、`sources`、`uncertainty`、`output_contract`。
- 每条 sentence change 包含：`sid`、`pid`、`original`、`revised`、`change_type`、`risk`、`reason`。
- 无法判断的修改进入 `uncertainty` / `qc.human_review`，不会被悄悄改掉。

## 对照指标

`compare.py` 在**同一输入**上比较基线与 Skill：

- 数字保留率、单位保留率、引用保留率；
- 限定强度守恒率；
- 术语一致率；
- 覆盖率与加权保留分。

指标是示例性、可复现的检查，不是正式排行榜分数；正式对照由平台生成。

## 依赖

Python 3.9+。PDF 抽取按 `PyMuPDF → pdfplumber → pypdf → pdftotext` 自动选择已安装后端；
其余脚本只用标准库。

## 已知限制

- 机器检查覆盖数字、单位、引用、否定、限定强度、术语形式与受保护片段；语义层面的
  “是否更地道”仍需评审。
- 不改变作者观点与结论强度是硬规则；遇到歧义会标注而不是强行改写。
- 不做版式还原；多栏/表格内文字依赖 PDF 文字层或 OCR 工具。
- 当前重点支持英文学术文本；中英混排会报告 `mixed_language`，不会静默统一。

## 维护

- 新学科：在 `templates/glossary_seed.csv` 增补术语。
- 新文体：在 `templates/style_guide.md` 增补规则。
- 新案例：放到 `examples/` 或 `tests/` 下，并明确标注“示例输出”。
- 不要在仓库中出现 Token、未公开稿件或正式测试答案。
