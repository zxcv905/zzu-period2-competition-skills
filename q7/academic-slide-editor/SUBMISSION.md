# Q7 提交说明（仅本地合成验证）

## 好任务

学术 PPT 的高频难题不只是生成整稿，更是“只改指定页，别把其他页和母版改坏”。本 Skill 把科研内容变更收束到 Agent 明确写出的 `deck_spec.json`，要求逐字证据、非重复备注与修改理由，并交付逐页 diff，让多轮编辑可以复核与恢复。

## 好作品

支持无模板时的原生从零生成，也支持真实 starting deck 的局部编辑。`pages.json` 是页面内容、页级证据和备注的单一事实源；`deck_spec.json` 只保留运行控制及动态契约实际值。默认标准库 OOXML 路径复制原 zip parts，只改目标 slide/notes/relationships；未指定 slide XML 保持逐字节一致，master/layout/theme/footer 保留。运行输出 `before.pptx`、逐页文本/备注/证据/XML 哈希 diff、`change_log`、可编辑 PPTX、实际 PDF 和逐页 PNG。placeholder 错误、源引用缺失、页数/时长冲突、溢出或渲染器缺失均形成诚实 partial。

## 好效果

本地合成验证涵盖 `pages.json` 驱动的三页生成和仅第二页编辑、两页未指定内容保护、页级证据/备注与逐页 diff、动态契约五类实际值、真实模板/主题继承、python-pptx 导入被阻止时的运行、XML/备注回读、LibreOffice 实际 PDF 与非空 PNG，以及错误证据、缺失输入、渲染降级和独立解包运行。

所有效果仅限本地合成证据，不杜撰平台对照、增益数值、官方评分或正式提交记录。
