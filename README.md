# ZZU Period 2 Competition Skills

公开发布九题的可复用 Skill 资源包。每个 `qN/` 下是独立提交目录，含根级 `SKILL.md`、可运行脚本、明确标注的合成示例、来源/导出校验和 `GITHUB_URL.txt`。

| 题目 | 作品目录 | 核心能力 |
|---|---|---|
| Q1 | `q1/editable-relationship-schematic/` | 来源约束的可编辑关系示意图，SVG/PDF/PNG 与几何、来源定位核验 |
| Q2 | `q2/source-value-chart/` | 源数据值到柱/线/散点的确定性映射，误差语义、单位和可编辑导出 |
| Q3 | `q3/biological-mechanism-pathway/` | 生物机制通路、区域与方向、来源绑定和 CJK 渲染 |
| Q4 | `q4/apparatus-technical-route/` | 实验装置、物料流向与技术路线的可编辑图形 |
| Q5 | `q5/graphical-abstract/` | 问题—方法—结果—结论四区图形摘要与阅读顺序 |
| Q6 | `q6/paper-to-presentation/` | 来源约束的原生 OOXML 学术演示生成 |
| Q7 | `q7/academic-slide-editor/` | 保留未指定页 XML 的受限 PPT 编辑与真实渲染 |
| Q8 | `q8/audience-timed-talk/` | 受众、主页/备份页、逐页时长和问答证据受控的报告 |
| Q9 | `q9/template-format-adapter/` | 模板、母版、版式、占位符和图片比例保持的格式适配 |

## 本地验证范围

- Q2：11 项常规回归和 15 项对抗回归。
- Q1/Q3/Q4/Q5 共用绘图内核：44 项扩展验证，包含真实导出、源定位、多帧栅格和独立解包运行。
- Q6–Q9 共用演示内核：24 项验证，包含原生 OOXML、真实页数、单位与时长、当前运行导出和模板范围保持。

这些结果是明确合成材料上的本地技术验证，不是平台固定案例成绩，也不是科学结论。各包的运行依赖、接口、限制和异常路径见各自的 `runtime.md`、`references/` 与 `examples/EXPECTED.md`。

## 公开核验

评审可通过上方目录直接查看本次作品。每个提交目录的 `GITHUB_URL.txt` 指向同一公开版本。源代码中不包含 GitHub/Playground 凭据，也不包含平台正式案例、白板或预制正式答案。
