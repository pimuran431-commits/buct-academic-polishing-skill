# 文献翻译（双语对照 · 术语锁定）

本作品是赛题 **阅读03｜文献翻译**（`product-arena-01-5a9928c1`）的参赛 Skill。

它把一篇英文科研论文（PDF / 文本 / Markdown / DOCX）加工成：

- 段落级中英双语对照（每段有稳定 `pid`、页码、章节、类型）；
- 被脚本强制执行、而不是只写在提示里的术语表；
- 数字、单位、公式、引用标记、否定与限定关系的自动核验；
- 明确的运行状态、证据定位、不确定项和人工复核清单；
- 结构化 `result.json`，并额外生成人类可读的 `bilingual.md`。

## 目录

```
SKILL.md                      Skill 本体（Agent 按此执行）
README.md                     本说明
environment/resources.yaml    资源清单与运行入口
scripts/extract.py            文本抽取与段落切分
scripts/glossary.py           术语抽取 / 术语表生成
scripts/align.py              段落对齐与完整性检查
scripts/check.py              数字、单位、公式、引用、否定、术语核验
scripts/assemble.py           生成 result.json / bilingual.md
templates/glossary_seed.csv   通用学术术语种子表
examples/                     最小示例（示例输出均标注为示例）
```

## 运行方式

```sh
python3 scripts/extract.py --case /input/case.json --work /app/work
python3 scripts/glossary.py --work /app/work --seed templates/glossary_seed.csv
# Agent 按 work/paragraphs.jsonl 写 work/translations.jsonl
python3 scripts/align.py --work /app/work
python3 scripts/check.py --work /app/work
python3 scripts/assemble.py --case /input/case.json --work /app/work --out /app/output
```

## 输入要求

- `case.json` 中应能找到一个或多个输入文件路径（PDF / txt / md / docx）；脚本也会扫描
  `/input` 目录和 `case.json` 中出现的文件路径。
- 若输入是扫描件、没有文字层，脚本会报告 `partial` 和受影响的页码，不会编造正文。
- 术语表格式：`term_en,term_zh,count,pids,pages,locked,notes`；`locked=1` 表示全篇强制统一。

## 输出约定

- `result.json` 至少包含：`case_id`、`status`、`bilingual_paragraphs`、`glossary`、`qc`、
  `sources`、`uncertainty`、`changes`、`output_contract`。
- 每个段落保留 `pid`、`page`、`section`、`type`、`source`、`translation`、`evidence`。
- 无法判断的内容进入 `uncertainty` 或 `qc.human_review`，不会被写成事实。

## 依赖

Python 3.9+。PDF 抽取按以下顺序自动选择已安装的后端：
PyMuPDF (`fitz`) → `pdfplumber` → `pypdf` → `pdftotext` 命令行。
其余脚本只用标准库。

## 已知限制

- 不做版式还原（多栏、图表内文字依赖 PDF 的文字层或 OCR 工具）。
- 术语抽取是启发式候选，最终译名由 Agent 确认并锁定。
- 机器核验只能发现"可机械比对"的偏差，语义审校仍需人工/评审。

## 维护

- 新学科：在 `templates/glossary_seed.csv` 增补术语。
- 新案例：放到 `examples/` 下，并明确标注"示例输出"。
- 不要在仓库中出现 Token、未公开论文或正式测试答案。
