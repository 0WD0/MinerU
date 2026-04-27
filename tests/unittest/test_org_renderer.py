# Copyright (c) Opendatalab. All rights reserved.

from mineru.backend.renderers.org import render_content_list_v2_to_org
from mineru.utils.enum_class import ContentTypeV2


def span_text(text: str):
    return {"type": ContentTypeV2.SPAN_TEXT, "content": text}


def span_eq(text: str):
    return {"type": ContentTypeV2.SPAN_EQUATION_INLINE, "content": text}


def test_org_renderer_from_content_list_v2():
    content_list_v2 = [[
        {
            "type": ContentTypeV2.TITLE,
            "content": {"title_content": [span_text("第1章 绪论")], "level": 1},
        },
        {
            "type": ContentTypeV2.TITLE,
            "content": {"title_content": [span_text("1.1 基本概念")], "level": 1},
        },
        {
            "type": ContentTypeV2.PARAGRAPH,
            "content": {
                "paragraph_content": [
                    span_text("#不是注释，令 "),
                    span_eq("x_1"),
                    span_text(" 为变量。"),
                ]
            },
        },
        {
            "type": ContentTypeV2.TABLE,
            "content": {
                "table_caption": [span_text("表 1-1 示例表")],
                "table_footnote": [],
                "image_source": {"path": "images/table.png"},
                "html": "<table><tr><td>A</td><td>B</td></tr><tr><td>1</td><td>2</td></tr></table>",
                "table_type": ContentTypeV2.TABLE_SIMPLE,
                "table_nest_level": 1,
            },
        },
        {
            "type": ContentTypeV2.IMAGE,
            "content": {
                "image_source": {"path": "images/flow.png"},
                "image_caption": [span_text("图 1-1 流程图")],
                "image_footnote": [],
                "content": "```mermaid\ngraph TD\n  A --> B\n```",
            },
        },
    ]]

    org = render_content_list_v2_to_org(content_list_v2, title="Demo")

    assert "#+title: Demo" in org
    assert "* 第1章 绪论" in org
    assert "** 1.1 基本概念" in org
    assert ":custom_id: chapter-1" in org
    assert ":custom_id: section-1.1" in org
    assert ",#不是注释，令 \\(x_1\\) 为变量。" in org
    assert "#+caption: 表 1-1 示例表" in org
    assert "#+name: table-1-1" in org
    assert "| A | B |" in org
    assert "#+caption: 图 1-1 流程图" in org
    assert "[[file:images/flow.png]]" in org
    assert ":CAPTURE:" in org
    assert "#+begin_src mermaid" in org
    assert "graph TD" in org
