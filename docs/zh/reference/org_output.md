# Org-mode 输出

MinerU 支持将解析结果直接渲染为 Org-mode（`.org`）文件。Org 输出基于后端无关的 `content_list_v2` 中间表示生成，而不是从 Markdown 二次转换，因此 pipeline、VLM、Office 后端可以复用同一套渲染逻辑。

## 适用场景

- 在 Emacs / Org-mode 中阅读、编辑和归档解析结果
- 保留标题层级、图片、表格、公式、代码块等结构化信息
- 将解析结果接入 Org-roam、笔记系统或基于 Org 的发布流程

## 命令行使用

`mineru` 新增 `--output-format` 参数：

```bash
mineru -p input.pdf -o output --output-format org
```

可选值：

| 值 | 输出 |
| --- | --- |
| `md` | 仅输出 Markdown（默认） |
| `org` | 仅输出 Org-mode |
| `both` | 同时输出 Markdown 和 Org-mode |

生成的 Org 文件命名为：

```text
{原文件名}.org
```

示例：

```bash
# 只生成 Org
mineru -p demo.pdf -o output --output-format org

# 同时生成 Markdown 和 Org
mineru -p demo.pdf -o output --output-format both
```

## API 使用

FastAPI 的解析接口新增表单参数 `return_org`，默认值为 `false`。

### 同步解析

```bash
curl -X POST http://127.0.0.1:8000/file_parse \
  -F "files=@demo.pdf" \
  -F "return_md=false" \
  -F "return_org=true"
```

JSON 响应中会包含：

```json
{
  "results": {
    "demo": {
      "org_content": "#+title: demo\n..."
    }
  }
}
```

当 `response_format_zip=true` 时，如果请求了 `return_org=true`，ZIP 包中会包含 `{原文件名}.org`。

异步任务接口 `/tasks` 使用同样的 `return_org` 参数，任务结果接口 `/tasks/{task_id}/result` 会按请求格式返回 Org 内容或 Org 文件。

## Python 调用

可以直接从 `content_list_v2` 渲染 Org：

```python
from mineru.backend.renderers.org import render_content_list_v2_to_org

org_text = render_content_list_v2_to_org(
    content_list_v2,
    title="Demo",
    author="MinerU",
)
```

也可以通过 `MakeMode.ORG` 从各后端的 `union_make` 路径获得 Org 文本。

## 渲染规则

Org 渲染器位于 `mineru/backend/renderers/org.py`，主要规则如下：

| content_list_v2 类型 | Org 输出 |
| --- | --- |
| `title` | Org 标题，并生成 `:custom_id:` |
| `paragraph` | 普通段落 |
| `list` / `index` | 有序或无序列表 |
| `interline_equation` | `\[ ... \]` 行间公式，缺少公式文本时回退为图片链接 |
| `image` / `chart` / `seal` | `#+caption`、`#+name` 与 `[[file:...]]` 链接 |
| `table` | 将 HTML 表格转换为 Org 表格 |
| `code` / `algorithm` | `#+begin_src ...` 代码块 |
| `page_footnote` | Org 脚注 |

行内内容会保留文本、行内公式、行内代码和链接等信息：

```org
令 \(x_1\) 为变量，调用 ~fit()~ 完成训练。
```

## 标题与锚点

渲染器会为标题生成稳定的 `custom_id`：

```org
* 第1章 绪论
:properties:
:custom_id: chapter-1
:end:

** 1.1 基本概念
:properties:
:custom_id: section-1.1
:end:
```

当部分后端把所有标题都导出为一级标题时，渲染器会进行保守的标题层级推断，例如：

- `第1章 ...` -> 一级标题
- `1.1 ...` -> 二级标题
- `1.1.1 ...` -> 三级标题
- `习题 1`、`例 1-1`、`定理 1-1` 等常见教材结构会映射到更合适的层级

## 图表、表格与捕获内容

图片、图表和复杂表格可能包含 OCR/VLM 生成的文本捕获结果。Org 渲染器会将这些内容保存在 `:CAPTURE:` drawer 中，避免丢失视觉块的附加信息：

```org
#+caption: 图 1-1 流程图
#+name: fig-1-1
[[file:images/flow.png]]

:CAPTURE:
#+begin_src mermaid
graph TD
  A --> B
#+end_src
:END:
```

复杂表格在转换为 Org 表格的同时，也可以保留原始表格截图链接，方便人工校对。

## 注意事项

- Org 输出依赖 `content_list_v2`，因此会随上游结构化解析质量变化。
- 标题层级推断是启发式规则，只处理常见教材/论文编号格式。
- HTML 表格会尽量转换为 Org 表格；复杂合并单元格会被展开，无法完整表达所有 HTML 表格语义。
- 页眉、页脚、页码和页边文字默认不会输出到正文。
