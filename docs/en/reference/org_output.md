# Org-mode Output

MinerU can render parsing results directly to Org-mode (`.org`) files. Org output is generated from the backend-neutral `content_list_v2` representation instead of being converted from Markdown, so pipeline, VLM, and Office backends share the same renderer.

## Use Cases

- Read, edit, and archive parsing results in Emacs / Org-mode
- Preserve structured information such as headings, images, tables, formulas, and code blocks
- Feed parsing results into Org-roam, note-taking systems, or Org-based publishing workflows

## CLI Usage

`mineru` provides the `--output-format` option:

```bash
mineru -p input.pdf -o output --output-format org
```

Available values:

| Value | Output |
| --- | --- |
| `md` | Markdown only (default) |
| `org` | Org-mode only |
| `both` | Markdown and Org-mode |

The generated Org file is named:

```text
{original_filename}.org
```

Examples:

```bash
# Generate Org only
mineru -p demo.pdf -o output --output-format org

# Generate both Markdown and Org
mineru -p demo.pdf -o output --output-format both
```

## API Usage

The FastAPI parsing endpoints accept a new form field, `return_org`, defaulting to `false`.

### Synchronous Parsing

```bash
curl -X POST http://127.0.0.1:8000/file_parse \
  -F "files=@demo.pdf" \
  -F "return_md=false" \
  -F "return_org=true"
```

The JSON response includes:

```json
{
  "results": {
    "demo": {
      "org_content": "#+title: demo\n..."
    }
  }
}
```

When `response_format_zip=true`, the ZIP result includes `{original_filename}.org` if `return_org=true` is requested.

The asynchronous `/tasks` endpoint uses the same `return_org` form field. `/tasks/{task_id}/result` returns Org content or an Org file according to the requested response format.

## Python Usage

Render Org directly from `content_list_v2`:

```python
from mineru.backend.renderers.org import render_content_list_v2_to_org

org_text = render_content_list_v2_to_org(
    content_list_v2,
    title="Demo",
    author="MinerU",
)
```

You can also use `MakeMode.ORG` through each backend's `union_make` path to obtain Org text.

## Rendering Rules

The Org renderer lives in `mineru/backend/renderers/org.py`. Main mappings:

| content_list_v2 type | Org output |
| --- | --- |
| `title` | Org heading with `:custom_id:` |
| `paragraph` | Plain paragraph |
| `list` / `index` | Ordered or unordered list |
| `interline_equation` | `\[ ... \]` display equation, falling back to an image link when math text is missing |
| `image` / `chart` / `seal` | `#+caption`, `#+name`, and `[[file:...]]` link |
| `table` | HTML table converted to an Org table |
| `code` / `algorithm` | `#+begin_src ...` source block |
| `page_footnote` | Org footnote |

Inline content preserves text, inline formulas, inline code, and links:

```org
Let \(x_1\) be a variable and call ~fit()~ to train the model.
```

## Headings and Anchors

The renderer generates stable `custom_id` values for headings:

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

When a backend exports all titles as level-1 headings, the renderer applies conservative heading-level inference, for example:

- `第1章 ...` -> level 1
- `1.1 ...` -> level 2
- `1.1.1 ...` -> level 3
- Common textbook structures such as `习题 1`, `例 1-1`, and `定理 1-1` are mapped to more suitable levels

## Figures, Tables, and Capture Content

Images, charts, and complex tables may contain OCR/VLM text captures. The Org renderer stores these captures in a `:CAPTURE:` drawer so additional visual-block information is not lost:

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

Complex tables can keep the original table screenshot link in addition to the converted Org table, making manual verification easier.

## Notes

- Org output depends on `content_list_v2`, so quality follows the upstream structured parsing result.
- Heading-level inference is heuristic and only targets common textbook/paper numbering patterns.
- HTML tables are converted best-effort into Org tables; complex merged cells are expanded and cannot preserve every HTML table semantic exactly.
- Page headers, footers, page numbers, and aside text are skipped by default.
