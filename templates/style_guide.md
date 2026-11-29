# 学术语言润色风格指南（最小编辑原则）

本指南约束 `academic-language-polishing` 的改写行为。目标不是“写得不一样”，而是
**在不改变事实、限定强度和作者主张的前提下，把硬错误改掉、把表达理顺**。

## 1. 最小编辑原则

- 只改有问题的词、短语或句子结构；正确的句子不要重写。
- 优先做局部替换（主谓一致、单复数、时态、冠词、介词、标点）。
- 长句只有在影响理解时才拆分；拆分后保留原有逻辑连接词。
- 不改变作者的论证顺序、段落顺序和句子数量（除非明确要求压缩）。

## 2. 语法与句法

| 类型 | 处理 |
| --- | --- |
| 主谓一致 | `studies shows` -> `studies show` |
| 时态 | 方法用过去时，结论用现在时；同一段落内保持一致 |
| 单复数 | `120 patient` -> `120 patients` |
| 冠词 | 可数单数前补 `a/an/the`；泛指复数不加 `the` |
| 悬垂修饰 | 把修饰语的主语补回或改写从句 |
| 长句 | 超过 45 词的句子优先在分号/逗号+连接词处拆分 |

## 3. 学术语域

- 避免口语：`a lot of` -> `many`；`got` -> `obtained`；`big` -> `substantial`。
- 避免绝对化：没有证据时不用 `prove`、`demonstrate`、`always`、`never`。
- 保留作者谨慎语气：`may`、`might`、`suggest`、`indicate`、`is associated with`。
- 不把相关性改写成因果：`associated with` 不等于 `causes`。

## 4. 限定强度（硬规则）

| 源文 | 允许 | 不允许 |
| --- | --- | --- |
| `may be associated with` | `may be associated with` / `might be associated with` | `proves` / `causes` / `demonstrates` |
| `suggests` | `suggests` / `indicates` | `shows` / `confirms` |
| `is consistent with` | `is consistent with` | `confirms` |
| `no evidence` | `no evidence` / `did not find evidence` | `evidence of` |

## 5. 术语与缩写

- 锁定术语全篇使用同一写法（大小写、连字符、单复数按术语表）。
- 缩写首次出现必须定义：`full name (ABBR)` 或 `ABBR (full name)`。
- 同一缩写在标题、摘要、正文、图注中含义一致。

## 6. 数字、单位、引用、图表

- 数字、单位、百分比、p 值、置信区间原样保留。
- 引用标记 `[12]`、`(Smith et al., 2020)` 原样保留。
- 图表指向 `Fig. 3`、`Table 2`、`Eq. (1)` 原样保留。
- 不新增材料外的事实、数据或引用。

## 7. LaTeX / Markdown

- 不修改 `$...$`、`$$...$$`、`\cite{}`、`\ref{}`、`\label{}`、`\begin{}...\end{}`。
- 不修改 Markdown 代码块与行内代码。
- 只改这些片段之外的叙述文字。

## 8. 不确定时

- 保留原句，写 `uncertainty`，不要猜。
- 术语冲突、文体不明、混排语言：报告，不静默统一。
