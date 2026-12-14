# PROJECT_HANDOFF — SuStaIn AD/MCI 研究项目交接

**版本：2026-12-13｜接手对象：ChatGPT 内的 Codex（可读取项目文件、操作服务器）**  
**接手入口：E1 首次真实 M1 冒烟实验，与 E0 影像 QC 收尾并行。**

## 0. 接手必读：当前状态及第一任务

本文件是进度快照和行动指南，不是已完成的论文实验报告。真实路径、挂载及服务器运行命令另见 `LOCAL_ENV_PRIVATE.md`，不得公开该私有附件。

| 项目 | 已确认状态 |
|---|---|
| 正式题目 | 基于 SuStaIn 的 AD/MCI 脑结构网络与认知功能联合演变建模 |
| 研究对象 | ADNI 临床 CU/MCI；Dementia 用于辅助建模或敏感性分析 |
| 数据主线 | T1 FreeSurfer → 区域形态与个体 MSN → Z-score SuStaIn 四模型 → 后续独立认知关联 |
| E0.2 目录扫描 | 三个限定范围全部完成，零错误 |
| E0.3 特征提取 | 5135 个已匹配 FS 目录，5129 成功、6 失败；41/41 批完成 |
| E0.4 暂定队列 | 4126 条候选关联，1789 人各一条基线：CU 763/MCI 732/Dementia 294 |
| MSN | 1789 人均有 68×68 矩阵；尚未完成网络指标有效性验证 |
| 四模型共同候选 | 基线 MMSE 方案 1669 人：CU 697/MCI 693/Dementia 279 |
| MCI 纵向候选 | 490 人有核对过的基线 MMSE 与 ≥180 天后实际 MMSE；其中 322 人至少两次未来测量 |
| 年龄、性别 | 1789/1789 精确匹配；站点 672 人冲突，教育来源待核实 |
| 影像 QC | 39 例体积分割图已生成；没有人工判读，表面未检查 |
| M1 | 首轮脚本已提供、仅做过模拟数据和模拟接口测试；未真实运行；pySuStaIn 安装状态未知 |
| M2–M4、纵向模型 | 尚未训练、尚无真实效应或预测指标 |

**用户于 2026-12-13 确认：M1 未执行；没有人工 QC；项目/环境无新更改；研究要求无变化；新助手为可直接操作服务器的 Codex。**

第一任务：读现有 M1 脚本与真实输入表头，优先解决同名 `diagnosis` 列合并的潜在错误（§8），核实真实依赖并执行 `--prepare-only`，再执行 160 人、4 特征、单亚型冒烟拟合。并行推进影像 QC。探索性拟合可以在正式 QC 前调通工程，但不可作为最终论文结果。不要从头运行数据盘点或重建已存在的 5129 份特征。

## 1. 背景、要求与研究边界

用户为山东师范大学计算机技术硕士，最初处于开题准备阶段，目前进入实验阶段；医学与疾病进展算法基础有限，需要 AI 协助实验、代码、文献、解释和论文写作。导师认可 2026-11-10 版开题报告；正式答辩完成情况、毕业期限没有明确记录，不自行补写。用户希望快速实际推进，减少重复环境检查及多轮纯审计，所有结论必须可理解、可复现、可答辩。

公开仓库：https://github.com/Ivian-S/sustain-ad-mci-research 。本次读到的公开 `docs/AI_HANDOFF.md`、`EXPERIMENT_LOG.md` 仍为 2026-11-20 旧状态（E0 待开始）。应以本次真实日志为准；不假定本地所有脚本已上传 GitHub。

- CU/CN 是临床认知正常，MCI 是轻度认知障碍，Dementia 是痴呆阶段；都不自动等于生物学确诊 AD。Aβ、Tau 等状态尚未核实，不把 CU 写为临床前 AD 或所有 MCI 写为 AD 所致 MCI。
- MSN 是同一受试者脑区的多维形态相似性，不是 DTI 白质纤维连接、fMRI 功能连接或群体协方差网络。
- SuStaIn 推断的是潜在异常事件顺序及亚型/阶段。阶段不是真实年月；横断面顺序不证明个体脑损伤先于认知下降或具有因果效应。
- 核心是独立后续认知关联；预测、Aβ 亚组、MCI 转化与外部验证须另具数据和设计。不能把模型内关联写成临床诊断能力。
- 不为了使用 GPU 或追求复杂度擅自增加其他模态、图神经网络、深度学习或新的核心算法。

## 2. 已确定的研究方案

| 模型 | 区域形态 | MSN 标量 | 基线认知 | 比较目的 |
|---|---|---|---|---|
| M1 | 是 | 否 | 否 | 形态基线 |
| M2 | 是 | 是 | 否 | 网络增量 |
| M3 | 是 | 否 | 是 | 形态认知联合异常模式 |
| M4 | 是 | 是 | 是 | 完整联合模式 |

RQ1：M2 对 M1、M4 对 M3 检验网络的稳定额外表征。RQ2：M3 对 M1、M4 对 M2 检验基线认知作用及共同异常事件相对位置。RQ3：亚型/阶段是否关联后续实际认知变化、是否具有额外解释价值。

主要认知输入暂建议 MMSE，三量表完整者作为敏感性分析；原方案允许根据训练内覆盖和冗余选择 1–2 项，尚未最终冻结。四模型主分析共享 QC 后人群、划分、形态特征、时间原点及评价条件；不同模型允许各自合理亚型数，原始似然及阶段号不可跨维度直接比较。

研究主线以仓库 `docs/EXPERIMENT_PLAN.md` 为依据：E0 匹配/QC/队列；E1 M1；E2 MSN 稳定性与筛选；E3 四模型；E4 纵向关联及消融；E5a 样本外预测、E5b Aβ 亚组为条件扩展。早期聊天曾提出概率耦合预测等建议，不是已批准必做模块。

创新性表述：已有研究涉及 SuStaIn、MSN、多模态/认知联合和纵向验证；拟贡献为本队列中 T1-MSN 的有效增量、受控四模型对照、联合事件模式和未来认知验证。不得宣称首次提出这些算法，不预设 M4 优于 M1；阴性结果同样报告。网络路线无法成立需与导师讨论，不擅自改题。

## 3. 环境、工程和权限

Linux，48 个逻辑 CPU 线程，4×RTX 3090，空间充足；历史 `sustain-audit` Conda/Python 3.11.18，用户确认无变更。真实路径见私有附件。共享 ADNI 经 CIFS 只读挂载，包含 `data`、`processed_data`、`raw_data`、`recon_all_new`。不能直接 SSH 到数据主机，不写共享盘，不重新挂载或获取新权限。SuStaIn 主要 CPU 计算；四张 GPU 不是必需。

本地 `data/all.xlsx`：12,758 数据行×955 列，一个工作表，多来源后缀列并列。**同一 Excel 行不是同一临床访视。** 历史 E0.1 Git SHA 为 `ace6a25ba8826f2a5dadeabfd546e28d5493ec96`，不等于本次重新核实的 HEAD。接手记录当前 SHA 与工作树即可，不重置用户改动。

目录约定：
```text
SuStaIn/
├── scripts/          # 新脚本必须放这里；旧审计脚本可能仍在 results/data_audit/
├── data/all.xlsx     # 私有
├── docs/             # AI_HANDOFF, EXPERIMENT_PLAN, EXPERIMENT_LOG,
│                     # DATA_AUDIT_SUMMARY, LITERATURE_MATRIX, LOCAL_ENV_PRIVATE
└── results/data_audit/
    ├── e0_2/
    ├── e0_3_probe/
    ├── e0_3_full/
    ├── e0_4/
    ├── model_readiness/
    ├── e0_5_review/
    └── m1_smoke/     # 待生成
```
以上为历史布局，不是本次远程 ls。实际文件和依赖优先，未确认的历史脚本位置不硬编码重写。新脚本统一 scripts，结果留 results，文档留 docs。稳定后整理复用模块，避免堆积重复脚本。

Codex 可以在项目中读文件、修复代码、做小规模实验，直接汇报真实结果。能力不等于授权任意写入原始数据、删除旧成果、公开患者信息或启动高成本任务。修改前读实际脚本，采用新 run ID 保存旧结果。原始 Excel、MRI、路径索引、患者级表、拆分文件、模型 pickle、内部路径脚本均保持本地私有，历史 `results/data_audit/` 已忽略于 Git，但 `scripts/` 内硬编码私有路径的文件须单独检查。`.gitignore` 不保护已跟踪文件；不要盲目 git add . 或 push。遵守实验室/ADNI 数据使用与发表协议，不上传受限资料。安装依赖前核实实际版本，优先独立可复现建模环境，避免破坏已验证的数据处理环境。

## 4. 实验历史与真实证据

本次重新读取的五份上传汇总涵盖 E0.3 probe、E0.3 full、E0.4、model readiness、E0.5。早期部分原始附件未恢复，V1–V4、E0.1、E0.2 数值来自已读仓库文档及先前真实日志记录；需精确追溯时直接读服务器原始结果，不用重新运行。

### 4.1 V1–V4 与 E0.1

| 阶段 | 已完成 | 限制 |
|---|---|---|
| V1 | 发现 ADNI 影像及 FS 产物 | 部分目录遍历 |
| V2 | 12,758×955 宽表，按来源识别字段；注册映射约 3221 人；有效 MMSE 2890 人 | 临床/元数据覆盖，不代表影像 |
| V3 | 日期候选 1830 人，CU 788/MCI 765/Dementia 277 | 未确认实体及 QC |
| V4 | 821 个基础 stats 成套目录、444 个与 Excel 相交的 PTID | 扫描未完成，不能作最终规模 |
| E0.1 | 只读挂载、四目录、Excel 核心字段、审计脚本检查；READY_FOR_TARGETED_MATCHING=True | 不是模型环境验证 |

V2 前的早期 schema 统计有字段识别错误，已弃用。E0.1 有两份历史 JSON 未找到（02_processed_data.json、03_recon_all_new.json），不影响后续已完成成果。无需重跑。

### 4.2 E0.2 定向索引

2026-11-20 最终汇总 UTC 12:09:17，验证约 12:10:53。三个限定范围完成、errors=0、pending=0、JSONL 无重复/损坏行。

| 范围 | scanned_dirs | seen | 索引记录 |
|---|---:|---:|---:|
| fs_recon (recon_all_new) | 1108 | 9071 | 363 FS |
| fs_processed (processed_data) | 15438 | 140925 | 5114 FS |
| t1_nii (data/T1_nii) | 3 | 16617 | 8309 NIfTI |

FS 索引 5477 目录，5476 个 stats 三件套完整。历史源匹配计数：5135 image_id_path_candidate、342 path_id_not_in_xlsx、1 incomplete_fs_stats；三项加总比目录数多 1，正式流程图前核对计数口径，不自行改数字。5135 条候选关联涉及 1963 不同 PTID；Excel 中 T1 去重 (PTID,ImageID,Study Date) 12333 条。

临床状态：4132 date_window_candidate；736 no_diagnosis_within_180d；263 no_cognition_within_90d；4 unresolved_identity。4131 条强 ID 且日期诊断/认知候选涉及 1789 人。所有 5135 条为路径 ID 候选；日志 ID present=5135、mismatch=0 是线索，不是同次原始影像严格证明。早期 ID 冲突检查可能只比较 Excel 中已知 ID，需针对性复核。

NIfTI 路径：1242 条候选 PTID+ImageID 对应；3893 未在限定的 data/T1_nii 找到；另 6 条多个路径是附加歧义统计。不能认定 3893 条原 MRI 丢失；可能位于其他目录或由 FS 保留重建输入。按具体 ID/日志定位，勿重扫全共享盘。

组别候选 CU 807/MCI 802/Dementia 414，有同一候选行基线 MMSE 与≥6月标记者 548/542/178；有跨访视组别重叠，不能求和当独立人数。后续以 E0.4 每人一条基线为准。

### 4.3 E0.3 FreeSurfer/MSN

小样本：10 MCI+10 CU，20/20 成功，(20,68,68)；eTIV、orig.mgz 或 mri/orig/001.mgz、日志输入相符 Image ID 线索均 20/20。左右 stats 都有 CurvInd、FoldInd、GausCurv、GrayVol、MeanCurv、NumVert、StructName、SurfArea、ThickAvg、ThickStd。实际耗时 3.61 秒。

全量：5135 个 FS 处理目录，5129 成功（99.883%），6 失败，0 未处理，41/41 批完成。失败原因：nonpositive_ThickAvg=1；missing_cortical_regions_count_1=3；missing_cortical_regions_count_2=1；missing_stats_file=1。60 个 PTID/ImageID 组合有重复关联行；不是 60 人。日期匹配组覆盖仍为 807/802/414。全量实际耗时未收到，不将预估填成实测。

### 4.4 E0.4 暂定基线与真实访视

5129 特征、5135 关联、4126 合格预 QC 候选行，1789 个不同 PTID，选择 1789 条最早合格基线。拒绝原因（重叠）：clinical_date_window_not_matched 1003、missing_or_unknown_diagnosis 740、invalid_MRI_or_index_date 1003、missing_identity_or_scan_id 4、feature_extraction_not_successful 6。不可相加为排除人数。

224 人不同候选访视出现多个诊断组；同扫描多关联及多 FS 目录组均 53；同一扫描标签冲突 0。实际认知记录 19524 行（含基线前/后和多个量表，不是独立访视人数）；同日评分冲突 0，旧未来 MMSE 标记不一致 0，旧基线评分与来源不一致 0。耗时 152.68 秒。粗略形态异常标记为空不是视觉 QC 合格。

| 按基线诊断 | CU | MCI | Dementia | 合计 |
|---|---:|---:|---:|---:|
| 暂定基线 | 763 | 732 | 294 | 1789 |
| 来源核对的基线 MMSE | 697 | 693 | 279 | 1669 |
| 基线 ADAS13 | 523 | 588 | 248 | 1359 |
| 基线 CDR-SB | 692 | 685 | 280 | 1657 |
| 基线 MMSE + ≥180 天 MMSE | 493 | 490 | 125 | 1108 |
| 基线 MMSE + 宽 12 月窗口 | 277 | 392 | 114 | 783 |
| 基线 MMSE + 宽 24 月窗口 | 210 | 204 | 34 | 448 |
| 基线 MMSE + 至少两次未来 MMSE | 320 | 322 | 45 | 687 |

### 4.5 Model readiness

实测 4.6 秒。1789 人 MSN 全匹配，41 NPZ 批无验证错误，0 个 FS key 被多个患者复用，候选特征缺失计数为空；无训练。

| 预 QC 模型输入 | CU | MCI | Dementia | 总数 | MCI 基线及≥180d 随访 |
|---|---:|---:|---:|---:|---:|
| M1 形态 | 763 | 732 | 294 | 1789 | 490 |
| M2 形态+MSN | 763 | 732 | 294 | 1789 | 490 |
| M3 形态+MMSE | 697 | 693 | 279 | 1669 | 490 |
| M4 形态+MSN+MMSE | 697 | 693 | 279 | 1669 | 490 |
| M3/M4 三量表扩展 | 453 | 541 | 233 | 1227 | 438 |

MRI 到预测 index 间隔：中位 3 天、p05=0、p95=86.6、范围 0–171 天；69 人超过90天，无负或不可解析日期。未来采用较严格窗口敏感性。纵向重复 PTID/instrument/date 行数为 0。MSN 负边比例中位 0.51141、p05 0.50132、p95 0.52371、范围 0.49078–0.53863；较窄，不等于已证无效。QC 优先列表 39 例（随机与异常混合，不代表全队列）。

### 4.6 E0.5 协变量及 QC 渲染

1789/1789 精确匹配 T1 年龄/性别；M=890，F=899；年龄50.5–94.7岁。site_conflict=672、site_missing_or_ambiguous=672；education_conflict=44、education_missing_or_ambiguous=771（不要重复相加）。39/39 MRI 体积分割图已渲染，未人工判读，未完成 white/pial 表面检查。实测 284.07 秒（约4分44秒）。

| 分组 | 年龄/性别 | 无冲突登记站点候选 | 暂定教育 |
|---|---:|---:|---:|
| CU | 763 | 397 | 479 |
| MCI | 732 | 487 | 410 |
| Dementia | 294 | 233 | 129 |
| 全部 | 1789 | 1117 | 1018 |

SITEID_reg 不一定是本次 MRI 采集站点，教育无明确来源对齐。首轮 M1 只使用完整年龄/性别与形态；不因站点缺失删除 672 人，不猜站点或教育。

### 4.7 当前未开始的 E1

m1_sustain_smoke.py 已提供，模拟测试不代表 pySuStaIn 真正训练。用户确认未执行；无任何真实拟合耗时、阶段、亚型、PVD、模型性能或下游认知分析。正式拆分也未冻结。


## 5. 已有代码与文件契约（复用，不重建）

历史代码由网页助手逐步生成并交给用户运行，不保证全部已入 Git。以下文件名来自已有代码和实际日志；以服务器副本为准。历史脚本曾放 results/data_audit，后来用户要求统一 scripts。全量 FS/MSN 脚本依赖同目录的 probe 解析器；不要贸然移动依赖。若未执行的 M1 文件尚未复制到服务器，查现有下载或按 §9 最小实现。

| 代码 | 职责 | 状态 |
|---|---|---|
| V1–V4 审计程序 | 盘点、宽表及元数据、早期文件匹配 | 历史完成；文件名以本地为准 |
| `e0_quickstart_private.py` | E0.1 现有环境及审计文件检查 | 已执行 |
| `e0_2_targeted_index_match_private.py` | E0.2 定向 BFS、断点索引、临床关联 | 已完成全部范围 |
| `e0_2_validate_local_private.py` | 本地 CSV/JSONL 验证 | 已执行 |
| `e0_3_fs_msn_probe_private.py` | 20 例 FS stats/MSN，提供通用解析函数 | 已真实验证 |
| `e0_3_extract_all_fs_msn_private.py` | 复用 probe，按 FS 目录分批特征提取 | 已 41/41 |
| `e0_4_build_cohort_longitudinal_private.py` | 暂定基线与真实量表访视重建 | 已执行 |
| `model_readiness_qc.py` | 特征交集、网络矩阵核对、QC 优先级 | 已执行 |
| `e0_5_covariates_visual_qc.py` | T1 协变量及 39 例体积分割图 | 已执行渲染，人工未做 |
| `m1_sustain_smoke.py` | 真实 ZscoreSustain 首次拟合 | 仅代码/模拟测试，未在服务器执行 |

### 5.1 E0.2

以下所有输出均以 `results/data_audit/` 为根。E0.2：

```text
e0_2/
  state_fs_recon.json
  state_fs_processed.json
  state_t1_nii.json
  index_fs_recon.jsonl
  index_fs_processed.jsonl
  index_t1_nii.jsonl
  fs_t1_clinical_candidates.csv
  qc_review_sample_20.csv
  aggregate_summary.json
  shareable_summary.txt
  e0_2_validation_summary.txt
  e0_2_validation_summary.json
```

FS 索引 JSONL 常用字段：`scope, subject_dir, stats_dir, complete_triple, present_stats, ptids, image_ids_path, image_ids_log, path_date_hints, has_norm, has_aparc_aseg, has_lh_white, has_orig_mgz, has_orig_001_mgz`。T1 JSONL：`scope, path, ptids, image_ids_path, path_date_hints`。三处扫描均完成，无需续扫。早期分范围独立时间预算，跳过 mri/surf 等重目录，按目录检查点续扫；最终只需读取已有索引。

候选 CSV 字段：
```text
fs_scope,fs_subject_dir,fs_complete_triple,fs_has_norm,fs_has_aparc_aseg,
fs_has_lh_white,fs_ptid_status,fs_image_id_path,fs_image_id_log,
source_match_level,candidate_scan_count,ptid,rid,image_id,study_date,
image_id_other_dates,t1_nii_path_count,
diagnosis,diagnosis_date,diagnosis_source,diagnosis_delta_days,
MMSE,MMSE_date,MMSE_delta_days,ADAS13,ADAS13_date,ADAS13_delta_days,
CDRSB,CDRSB_date,CDRSB_delta_days,index_date,MMSE_followup_ge_6m,
MMSE_around_12m,MMSE_around_24m,visit_match_status
```
`image_id_path_candidate`、`image_id_log_candidate` 是线索等级，不是确切来源验证。保留多 ID、多日期、不在 Excel、源冲突等标记供定向排查。

### 5.2 E0.3

- `e0_3_probe/`：`private_roi_features_probe.csv`、`private_msn_probe.npz`、`private_qc_probe.csv`、`summary.json`、`shareable_summary.txt`。
- `e0_3_full/`：`run_config.json`，`chunks/batch_00000.npz` 至 `batch_00040.npz` 及对应 JSON，`fs_features_wide_private.csv`、`fs_clinical_linkage_private.csv`、`aggregate_summary.json`、`shareable_summary.txt`。

按独立 FS 目录排序分批（默认128），NPZ 先保存再标记批完成；配置含输入、解析器及脚本哈希，禁止混用不同批大小/输入快照。`fs_key` 为 FS 路径 SHA256 前20个十六进制字符，作为本地 join key，非可公开匿名 ID。

NPZ 数据：`fs_keys`、`morphometry` (n,68,5)、`msn` (n,68,68)、`aseg_volumes` (n,6)、`etiv`、`roi_names`、`metric_names`、`volume_names`。以 `allow_pickle=False` 读取，检查数组名称及节点顺序，不用批次自然顺序连接。

宽表每 FS key 一行：`fs_subject_dir,etiv,fs_orig_present`、`aseg__<label>` 六项、`roi__<hemi_roi>__<metric>` 340项、MSN 初步统计。关联表保留原候选字段及 `fs_key,feature_extraction_ok`；一个处理目录可有多临床关联，不按行号 join。6 失败的处理结果留记录；除非确有合格源扫描且不可替代，不批量重跑 FS。

### 5.3 队列与协变量产物

| 相对 `results/data_audit/` 文件 | 数据契约与用途 |
|---|---|
| `e0_4/selected_baseline_private.csv` | 每 PTID 一条暂定基线；含身份/FS key、study_date/index_date、诊断、认知 |
| `e0_4/eligible_candidates_private.csv` | 4126 条合格预 QC 候选；保留备选扫描、重复处理和纵向影像线索 |
| `e0_4/followup_by_subject_private.csv` | 基线 MMSE/ADAS13/CDRSB 和 `baseline_*_verified`、未来标记与第一次≥180天 MMSE 等 |
| `e0_4/longitudinal_cognition_private.csv` | `ptid,rid,diagnosis,baseline_image_id,index_date,instrument,visit_date,days_from_index,value,time_role` |
| `e0_4/conflicting_visits_private.csv` | 同日分数冲突；历史结果无冲突记录 |
| `e0_4/visual_qc_sample_private.csv` | 早期 QC 样本，不是最后 39 例 |
| `model_readiness/candidate_raw_model_inputs_private.csv` | 1789 人形态、MSN、认知原始候选输入；尚未标准化，不是 SuStaIn Z-score |
| `model_readiness/visual_qc_priority_private.csv` | 39 例 FS 路径及选择理由 |
| `e0_5_review/scan_covariates_private.csv` | `ptid,rid,image_id,study_date,diagnosis,fs_key,fs_subject_dir,age_T1,sex_T1_raw,site_reg,education_reg_candidate` 及冲突标记 |
| `e0_5_review/qc_montages/qc_*.png` | 39 个私有 MRI 体积分割图（橙色海马，青色皮层标签） |
| `e0_5_review/qc_ratings_template_private.csv` | 人工评级及备注待填，不应被重跑覆盖 |
| 各阶段 `aggregate_summary.json`、`shareable_summary.txt` | 优先读实际汇总，必要时就地核实私有明细 |

## 6. 关联、时间、认知与协变量的具体方法

### 6.1 临床宽表字段

| 来源 | 已识别的字段 |
|---|---|
| 注册 | RID_reg、PTID_reg、SITEID_reg |
| T1 | Subject ID_T1、Image ID_T1、Study Date_T1、Archive Date_T1、Age_T1、Sex_T1 |
| 诊断 | RID_DXSUM、EXAMDATE_DXSUM、DIAGNOSIS_DXSUM、DXCURREN_DXSUM、DXCHANGE_DXSUM |
| MMSE | RID_MMSE、VISDATE_MMSE、MMSCORE_MMSE |
| ADAS13 | RID_ADAS、VISDATE_ADAS、TOTAL13_ADAS |
| CDR-SB | RID_CDR、VISDATE_CDR、CDRSB_CDR |
| 教育候选 | PTEDUCAT（无明确来源后缀） |
| UCBERKELEY | RID、PTID、VISCODE、VISCODE2、SCANDATE、LONIUID、TRACER、qc_flag、AMYLOID_STATUS、CENTILOIDS 等加 _UCBERKELEY 后缀；另观察到 AMYLOID_STATUS_COMPOSITE_REF_UCBERKELEY |

实际表头及 ADNI 数据字典优先。用注册源建立无歧义 RID↔PTID；T1 按 PTID+ImageID+实际扫描日。历史归一化去 ADNI_ 前缀，ImageID 规范 I+数字。Study Date 是扫描日，不用 Archive Date。不同源通过各自 RID/日期索引，不按同一 Excel 行连接。

### 6.2 临床窗口与基线选择

历史 E0.2 诊断窗口 MRI±180天，认知±90天。最近记录等距时偏向早期日期；诊断优先 DIAGNOSIS、DXCURREN、DXCHANGE。正式须核实不同 ADNI 阶段诊断编码，DXCHANGE 转变代码不能简单当类别码。原最近记录逻辑可能未显式解决同日冲突，E0.4 的分数检查不能代替诊断源编码验证。

`index_date = max(Study Date, 选中诊断日期, 所有选中基线认知日期)`，用较晚时点确保不使用未来输入。若 M1/M2 不用认知，仍可为四模型公平比较保持同一原点；若重新定义，预先固定并重算随访，不能混用。

E0.4：FS 特征完整、ID 线索、身份、日期窗口诊断且至少一项认知，有效 MRI/index 日期 → 同一 PTID/date/imageID 的技术重复按粗异常标记数、FS 核心文件存在、NIfTI 路径线索、稳定 FS key 排序 → 每 PTID 选最早合格 T1。若同扫描诊断冲突则待核查。基线选择不根据未来分值或是否有未来分值。QC 后排除时可按预定义规则选下一个合格候选，但须重建基线及随访。早期诊断标签随日期变化的224人不是天然错误。最终模型按受试者而非访视划分。

### 6.3 实际认知访视

独立读 Excel 的来源专用 RID/日期/值，合法范围暂 MMSE 0–30、ADAS13 0–85、CDR-SB 0–18；同 RID/量表/日相同值去重，不同合法值标记排除；基线值与原始日期一致才 verified。正式核对量表和缺失编码。

实际时间 `days_from_index = visit_date - index_date`。旧覆盖规则：≥180d 为 6 月后；12 月窗口180–545天；24月窗口550–910天。宽窗口仅统计覆盖，不是精确预测时点。long 表含 pre_index、at_index、post_index_under_6m、followup_ge_6m；正式按预定结局选取，时间可 days/365.25。至少两次未来测量有利于估计轨迹，不等于个体斜率可靠。不可把 19524 条含多个量表/时点的记录当 19524 次独立访视。

### 6.4 协变量

E0.5 Age/Sex 精确到同次 T1，现有 M1 编码 M=1、F=0。站点按 RID_reg 获取 SITEID_reg，672 人多值冲突；这可能涉及跨站、登记变更或表构建，不是 MRI 采集站点可靠证据。正式优先寻找同扫描采集设备、场强、协议、站点；不猜 PTID 前缀或随意 ComBat。教育 PTEDUCAT 仅暂按注册同行取值，未经来源确认不可用于正式调整；先找正确教育源表、RID 和缺失编码。首轮模型不因这两项缺失删样本。

## 7. 形态、MSN 与 SuStaIn

### 7.1 FS 形态

实际解析 `stats/aseg.stats`、`lh.aparc.stats`、`rh.aparc.stats`，从 # ColHeaders 按 StructName 获取，aparc/Desikan–Killiany 每半球34个 ROI，共68，顺序固定为左34+右34（以 NPZ roi_names 为准）。五个区域维度为 `ThickAvg` (mm)、`SurfArea` (mm²)、`GrayVol` (mm³)、`MeanCurv`、`GausCurv`（曲率定义/单位核对 FS 版本）。aseg `Volume_mm3` 提取 `Left-Hippocampus, Right-Hippocampus, Left-Amygdala, Right-Amygdala, Left-Lateral-Ventricle, Right-Lateral-Ventricle`，从 # Measure 读 eTIV。没有强行把皮层下区域加入 MSN。

### 7.2 已实现的个体网络

每个受试者形态 X ∈ R^(68×5)。每指标分别在该人68个 ROI 间标准化，再对任意两个 ROI 的五维标准化轮廓计算 Pearson 相关：

```
Z[r,k] = (X[r,k] - mean_over_ROI(X[:,k])) / std_over_ROI(X[:,k])
A[r,s] = PearsonCorr(Z[r,:], Z[s,:])
```

原型保存完整有符号 68×68 A，[-1,1]、对称、对角线1，未稀疏化，1789 个选中矩阵已通过数值检查。受试者内跨区域标准化不同于跨人训练参考标准化。此方法是 ROI 级 T1-only MSN，不是顶点级分布 MIND，也不是白质连接。实际计算图路径需去自环并定义正负边、权重转距离、密度/断连；不能将负权直接当距离。

数学风险：五维向量计算 Pearson 时再中心化，理想相关矩阵的秩最多4（浮点误差除外）。厚度/体积/面积存在共线性；边估计可能敏感。负边比例约0.5的狭窄分布可能部分来自构网几何约束，不等于已证明无效。应通过参数敏感性和真正重复扫描（若合格）评估，而非将2278条边全部输入 SuStaIn。

### 7.3 候选原始模型特征（非最终配置）

M1 10项：`morph_bilateral_<roi>_thickness_mm`，左右厚度平均；roi 为 entorhinal、parahippocampal、inferiortemporal、middletemporal、fusiform、precuneus、posteriorcingulate、inferiorparietal 共8个，加 `morph_left_hippocampus_fraction_etiv`、`morph_right_hippocampus_fraction_etiv`（对应体积/eTIV）。左右平均可能掩盖侧化；eTIV 比值是初步方案，不盲目重复校正。

MSN 5项候选：
1. `msn_mean_abs_similarity`：上三角非对角边的绝对值平均。
2. `msn_negative_edge_fraction`：上三角负边比例。
3. `msn_within_hemisphere_abs_mean`：两个半球内非对角边绝对值平均。
4. `msn_between_hemisphere_abs_mean`：跨半球边绝对值平均。
5. `msn_positive_node_strength_cv`：保留正边、负值置0、去自环；节点平均正边强度的变异系数。

这些不是已验证的全局/局部效率。总体绝对均值是半球内和跨半球均值的加权组合，有结构性冗余；不能全部无条件作为 biomarker。正式可用少量有文献依据的全局/局部/节点特征，评估选择、方向、可靠性；明显非单调不直接用于 Z-score SuStaIn。

M3/M4 候选 baseline_MMSE、baseline_ADAS13、baseline_CDRSB，以 verified 且合法值为准。MMSE 越低损伤越重，ADAS13/CDR-SB 通常越高异常越重，正式检查编码。

### 7.4 SuStaIn 输入与推断

官方 Python 实现 https://github.com/ucl-pond/pySuStaIn 。`ZscoreSustain` 接受 N×M 标量异常 Z-score 矩阵、每 biomarker 的 `Z_vals` 阈值、`Z_max`、标签、起点、最大亚型数及 MCMC 参数等。MSN 先提取标量，不直接塞邻接矩阵。

首轮形态萎缩标准化：训练 CU 内拟合每个特征期望 m_j(age,sex,...) 和残差标准差 s_j，`damage_Z = (m_j(c) - x_j)/s_j`；升高异常指标反向定义。仅训练参考/折内拟合；held-out 使用冻结参数。CU 不一定 Aβ 阴性；报告参考局限。现有冒烟截断 [0,5] 是工程试验，不是通用必须规则；会改变分布和上界信息，保留未截断残差，正式查论文与实际实现后做敏感性分析。

SuStaIn 分段线性事件模型联合估计亚型序列、比例与阶段，MCMC 描述事件位置不确定性；保存 PVD、序列、后验，不仅硬标签。跨模型维度、事件数不同，原始 likelihood 或 stage 不可直接比较。

## 8. 技术债务与优先处理

| 优先级 | 问题 | 解决方式 |
|---|---|---|
| P0 | 真实 M1 从未执行 | 实际依赖/API、prepare-only、小型 fit |
| P0 | M1 潜在 diagnosis 重名列合并错误 | 读源码及真实表头，修复/测试 |
| P0 | 39 例图无人工判读，全队列未 QC | 人工复核与全队列规范 QC，冻结纳排 |
| P0 | 原始重建输入证据不足 | FS 实际输入声明、同次 ID/日期、源位置、版本；歧义病例隔离 |
| P1 | 诊断源映射、日期窗口未正式冻结 | 核对编码、窄窗口敏感性 |
| P1 | MSN 可靠性、单调异常方向与冗余未验证 | 训练内分析、参数敏感性与重测 |
| P1 | 站点冲突、教育来源不明 | 找正确源；暂用年龄性别，不静默填充 |
| P1 | 正式共同队列、划分和模型配置未冻结 | QC 后建立同人群 split，折内拟合 |
| P1 | 纵向结局及失访尚未正式定义 | 真实时间、预定结局、独立评价 |
| P2 | Aβ 状态及 PET QC 未核实 | 仅条件性扩展 |
| P2 | 公开文档过旧，硬编码私有路径 | 更新唯一入口，配置与源码分离 |

### 8.1 接手前发现的 M1 合并风险（未实际触发）

历史 m1_sustain_smoke.py 的 records() 读取 a=原始候选表、b=协变量表：
```python
df = a.merge(b, on=["ptid","rid","image_id","fs_key"],
             how="left", validate="one_to_one", indicator=True)
# 后续直接引用 df["diagnosis"]
```
两份真实表按历史输出都带 diagnosis，亦可能共享 study_date、fs_subject_dir。pandas 默认产生 diagnosis_x、diagnosis_y，随后 KeyError。模拟 b 当时只含 key+年龄+性别，未覆盖重名字段。**是源码审查发现的潜在问题，不是服务器已出现的错误。**

Codex 读取实际文件核实：先校验四键与诊断/日期一致性，再将协变量表投影到键+age_T1+sex_T1_raw 等明确字段，或显式后缀并验证；合并必须1789行、PTID 唯一且全部匹配；数值有限/为正。用具有真实重名列的 fixture 测试。若本地已修复则不重复。另注意：
- 现有 M1 `OUT` 应为 `results/data_audit/m1_smoke/`，旧草稿 `results/m1_smoke/` 非最终约定。
- 历史脚本按输入/脚本哈希生成 run ID；正式应加入 pySuStaIn 版本及完整配置，避免旧 pickle 自动被读取而误记成新拟合。
- `plot=False` 不会自动产生最终 PVD；冒烟只有初步训练输出。正式需保存后验、序列、MCMC 诊断。
- E0.2 的日志 ID 记录可能只取 Excel 已知 ID 交集，不能保证无未识别的冲突。任意 mri_convert 行包含 ID 不是唯一原始输入证明。
- 早期 E0.5 曾提供 `--freeview-index`，是否存在以服务器实际 `--help` 为准。不支持时直接打开目标 FS 图像及表面，勿重跑协变量。
- 先核对实际输出列和当前源码；历史对话快照可能与成功运行的文件存在修订差异。不要因为旧草稿而重写已验证产物。

### 8.2 影像 QC 与来源

先读取39例优先清单、图和评级模板，保持 FS key/编号对应。用户确认尚未人工检查；`rendered` 不等于 `pass`。体积图核对脑掩膜、海马及皮层分割、明显运动/截断/错位；用 Freeview 多切面核对 white/pial 表面与解剖底图。没有图形会话可做离屏多切面表面投影或采用经验证的 FS QC 工具；不能在未观察表面时填 pass。AI 可辅助初筛，最终有疑问的病例需熟悉影像 QC 的研究人员复核。

39例混有随机与异常候选，不用于直接推算全队列通过率。所有拟纳入记录须满足预先定义的 QC：重建完成及版本、分割/表面、缺失/异常、来源一致性；复用已有官方 ADNI/实验室 QC 时核对同一 ImageID 和处理版本。统计异常用于优先复核，不把真实萎缩直接删除。记录 pass/review/fail/not_reviewed、原因、检查者/日期及协议。发现系统性异常时扩大对应处理批/版本的检查。

对未匹配当前 NIfTI 索引的 3893 条候选，先以实际 recon-all 输入声明和 mri/orig 文件及同次元数据定向核实；仅需要时按 ID 查其他目录。关键身份/来源歧义未解决的病例不能纳入正式队列。不重扫全盘，不写共享盘；必要补处理到本地受控位置并先评估成本。


## 9. Codex 首次接手：执行而非再次规划

### 9.1 立即执行顺序

1. 读取本文件和私有环境附件；读实际 `docs/EXPERIMENT_PLAN.md` 与现有脚本/汇总。记录当前 HEAD、工作树、关键输入哈希。不要重复确认用户已提供的环境信息。
2. 仅就地定位并核查：
   - `scripts/m1_sustain_smoke.py`
   - `results/data_audit/model_readiness/candidate_raw_model_inputs_private.csv`
   - `results/data_audit/e0_5_review/scan_covariates_private.csv`
   - `results/data_audit/e0_4/longitudinal_cognition_private.csv`
   - `results/data_audit/e0_5_review/qc_ratings_template_private.csv`
   无需重扫 MRI 共享盘或全读 Excel。若 M1 脚本尚未上传服务器，可按下述配置最小重建。
3. 修复真实存在的 §8.1 合并问题；在实际 CSV 表头或不含隐私的 fixture 上测试，检查身份关联和数值。核实 pySuStaIn 安装、依赖及真实 API，记录精确版本/commit；先运行官方模拟示例或极小真实实现测试。
4. 执行 M1 `--prepare-only`，验证 Z-score 与分组；再真实 fit。冒烟与 QC 并行，所有输出注明 PRE-QC 和 engineering-only。具体命令在私有附件。
5. 按 §8.2 推进影像 QC，形成纳排/复核状态；不因冒烟成功绕过正式 QC。首次汇报给用户真实执行结果、修复内容、运行耗时、发现问题、下一步。
6. 更新本地公开文档的进度（脱敏），避免重复维护多个相互矛盾入口。不私自 push。

### 9.2 现有 M1 冒烟配置（不代表正式参数）

| 参数 | 默认历史实现 |
|---|---|
| 原始人群 | 1789 形态完整候选 |
| 留出 | 20%，按基线诊断分层，未参与拟合 |
| 冒烟样本 | 从其余训练人群抽 65 CU + 65 MCI + 30 Dementia = 160 |
| 参考 | 65 个训练 CU |
| 特征 | morph_bilateral_entorhinal_thickness_mm、morph_bilateral_inferiortemporal_thickness_mm、morph_bilateral_precuneus_thickness_mm、morph_left_hippocampus_fraction_etiv |
| 参考调整 | 年龄中心75、性别 M=1/F=0；训练 CU 回归、残差 SD、统一萎缩方向 |
| 截断 | [0,5]，仅冒烟决策；记录截断比例 |
| Z_vals | 每项 [1,2]，4×2 共8事件 |
| Z_max | 每项 5 |
| 最大亚型数 | 1 |
| 初始化 | 1 |
| MCMC | 200 |
| 随机种子 | 20261124 |
| CPU | 默认 BLAS/OMP 限制1，use_parallel_startpoints=False |
| 输出 | results/data_audit/m1_smoke/<run_id>/ |
| 评价范围 | 无留出分期或预测；没有正式科学评价 |

prepare-only 预计数秒至1分钟，真实拟合预估5–30分钟或更久；尚无用户服务器实测，tmux 运行并计时。不要先扩大到高 MCMC、多亚型；依据实测扩大。

首次拟合验收：
- 确认调用真实 `pySuStaIn.ZscoreSustain` 而非 mock；记录依赖、commit、命令及数据版本。
- 参考 SD 有限且非零，Z-score 有限，人数和训练/留出不重叠；检查截断前后分布、极端值和组别分布（仅调试）。
- 序列、混合权重、亚型/阶段、后验的维度及数值正确，事件排列合法。本配置8个事件，阶段应为0–8（以安装版本定义为准）；检查是否阶段异常集中。仅1亚型不表示发现了唯一真实疾病亚型。
- 区分真正拟合和加载缓存；同配置可能自动读取 pickle。保留真实日志。
- 历史输出包括 `latest_shareable_summary.txt`、`<run_id>/config.json`、`summary_private.json`、`pilot_train_private.csv`、`untouched_holdout_private.csv`、`CU_reference_private.json`、`pilot_train_stage_private.csv`、`sustain_fit/pickle_files/`。路径以源码为准。历史 plot=False 不保存最终 PVD，正式运行需增加完整 PVD 和后验检查。
- 200 MCMC、1起点只是工程试验，不是正式收敛/亚型数依据。只有真实执行后才写拟合成功和实际耗时。

## 10. 后续正式实验路线与验收

下述为已批准研究范围内的执行建议。具体数值参数、主/次结局、模型选择规则未最终冻结，须依据训练数据、真实耗时、原文及用户确认记录版本。

### 10.1 E0 收尾：冻结合格队列

以1789人和4126条候选为起点，解决身份/源影像歧义、影像 QC、诊断代码、时间原点。保留备选合格扫描及排除理由。QC 通过后重新计算每模型有效人数、共同队列、各诊断组和实际随访跨度；不直接沿用1669/490。正式报告 CU/MCI 主解释与痴呆辅助训练的区别。确定基线日期、参考 CU 口径、QC 协议、源版本、诊断/认知数据字典及时间窗口。

验收：拟纳入样本满足统一 QC/来源标准；队列及结局可追溯，保留 flow chart、QC 版本、排除/替代规则、数据快照。若发现系统性问题，针对性核查而非重新全盘扫描。

### 10.2 E1 正式形态 M1

- 使用少量有临床依据的形态指标，参考 §7.3 的10项候选；固定特征单位、侧化、eTIV 处理和方向。不把冒烟四项/仅左海马当最终方案。
- QC 后设计受试者级开发/留出和训练内 CV（必要时嵌套）；同一人的所有访视不得跨折。固定所有模型共享 split。冒烟划分不是最终测试集。
- 缺失处理、协变量、参考 CU 归一化、跨人特征筛选及阈值选择只在训练折拟合。**官方内部 cross_validate_sustain_model 不会自动替你重拟合外部预处理；全队列标准化后再内置 CV 是泄漏。** 应外层逐折建数据和模型。
- 按实测逐步增加样本/事件数、候选亚型（可从1–3开始）、多次初始化及 MCMC；正式收敛、CV、重复种子及稳定性标准依据资源和文献确定。不能预设真实亚型数。
- 保存事件序列、最大似然参数、PVD、MCMC 似然及后验轨迹、亚型/阶段联合后验和置信度。留出用冻结模型和参考进行新受试者 staging；实际版本可检查 `subtype_and_stage_individuals_newData(data_new,samples_sequence,samples_f,N_samples)`。
- 处理重抽样的亚型标签置换：按序列相似度匹配后评价稳定性，不按亚型整数直接比较。

验收：可复现环境、正式 QC 队列、折内预处理与公平 split、亚型数量选择依据、稳定性和完整模型输出；M1 成功不等于临床有效。

### 10.3 E2 MSN 指标研究

复用已生成的68×68矩阵和68×5形态数组；不重跑 FS 或重复构造同一网络。明确相似度、节点顺序、负边、对角线、稀疏化/密度、权重转距离、断连策略。可在文献支持下试少量全局效率、局部效率、节点/模块或有符号指标，但先验证实现是否适用加权图，不能直接对负权算路径。

- 检查分布、方差、冗余、混杂、极端值；总体与半球均值存在代数冗余。
- 比较形态特征集合、标准化、相似度和阈值；若能取得 QC 合格的重复 MRI，区分真正重测与同扫描重复处理，估计可靠性及区间。若无真正重测，只报告参数敏感性。
- CU/MCI/Dementia 组间梯度不证明时间单调；结合真实重复 MRI 检查异常方向，明显不稳定/非单调指标不送 Z-score SuStaIn。
- MSN 由与形态相同的 T1 派生，不是独立模态；控制形态基线、特征数/事件数差异与冗余，检验增量而非拼接复杂度。
- 网络选择与全部跨人拟合只在训练内完成，不根据最终测试结局筛参数。

验收：稳定、可解释的少量网络标量、清楚的网络和指标字典、方向及敏感性证据。若无合适网络指标，保留 M1/M3 并暂停 M2/M4，与导师讨论核心路线，不强行拼接或伪造提升。

### 10.4 E3 四模型正式对照

主分析：QC 后共同人群，MMSE 单量表的1669是上游候选。三量表完整候选1227和 M1/M2 扩样1789的方案分别作为敏感性，不能混比。

- 同一人群、受试者级划分、形态集合、时间原点、预处理/参考原则、结局定义。M1/M2/M3/M4 每折独立拟合。
- 各自合理的亚型数和事件数；比较共同特征的相对事件位置/稳定性、后验置信与同一未来结局上的表现。不跨特征维度比较 raw likelihood，不直接相减 stage；归一化 stage 也不保证相同临床含义。
- 输出四组 PVD、序列、亚型/阶段分布、概率及不确定性、共同队列指标和失败记录。多次初始化/重抽样需对齐亚型标签。
- 网络去除、认知去除、特征数匹配、不同密度/特征组合及参考/时间窗口做适量敏感性；不反复挑留出最佳。

验收：受控、公平、可复现且无泄漏；允许无增量、失败或阴性结果。

### 10.5 E4 真实纵向认知关联（核心）

预先定义主要量表（建议 MMSE）、次要量表（ADAS13/CDR-SB）、观察窗口、纳排、协变量、失访处理、多重比较与统计模型。MCI 490/322 是当前可行性证据而非最终 n。

采用线性混合效应等，以 `days_from_index/365.25` 为真实时间，考察基线 stage×time、subtype×time 对后续认知变化的关联；根据共线性/亚型人数选择分开或组合模型。控制年龄、性别、基线认知；教育/站点经核验后再用。随机截距/斜率依据重复测量覆盖和模型诊断确定；检查天花板/地板、非线性、残差、失访与选择偏差。报告效应量、区间、受试者数、访视数、多重比较、诊断与稳健性，不只 p 值。

**M3/M4 已用基线认知作为输入，不能以同一个基线分数相关证明预测成功。** 用基线之后未进入模型的新测量、相对变化或调整基线的纵向效应。所有随访不进入 SuStaIn 输入/参考/特征选择。比较人口学+基线认知、原始形态与 M1–M4 在相同结局下的额外解释价值；有样本外评价时冻结训练模型后对留出者分期，并以同一人群/结局比较。区分模型内关联、内部留出、独立外部队列，不夸大。

验收：未来观测和时间原点可追溯，统计结果可复核，结论有边界；不以显著性作为阶段通过门槛。

### 10.6 E5a/b 条件扩展（可跳过）

E5a 若真实随访规模与时间窗口足够：预定12/24月等目标、容差和取值规则、留出及失访，比较人口学/基线认知、原始形态、SuStaIn 硬分期及联合模型，报告 MAE/RMSE、区间、校准。不能用旧宽窗口任一观测冒充精确时点。概率后验耦合回归是可追加研究，不是默认四模型的定义。若做 MCI 转化，需另核实事件/诊断/删失，490人有 MMSE 不代表有转化事件。

E5b Aβ 亚组：先核对 UCBERKELEY 数据字典、0/1编码、示踪剂、PET QC、日期（历史 ±365天仅候选）、身份。历史 V3 见状态0=1500条、1=1214条，系记录数且编码未核实，不是阳/阴性人数。只有满足条件才研究 A+ CU/MCI 或可靠阴性参考。不足就不做，避免将临床 CU 宣称为临床前 AD。

## 11. 复现、工作规范及汇报

每次运行记录 run ID、实际执行者/日期、Git SHA、数据/脚本/配置哈希、纳排/QC/划分版本、随机种子、特征字典、参考及预处理拟合范围、依赖版本、实际命令、线程/内存/耗时、缓存复用、输出/失败、限制与下一步。失败保留并注明作废或替代版本，不覆盖以美化结果。仅加载本项目受信任生成的模型 pickle。

用户希望快速有效推进：
- 不重复确认已有路径、目录、数据审计、样本量或重建已有数据；遇到问题自己先读取实际文件并修复。
- 每轮提供可执行任务、预计耗时（区分实测/预估）、CPU/GPU/内存、持久会话建议、输出和验收；新 Codex 能执行则优先执行并汇报，而非让用户逐条手动跑。需人工医学判读、数据权限、研究范围变化、高成本或外部动作时请求确认。
- 新脚本放 scripts，结果放明确忽略的 results 子目录；不要把个人路径或患者信息写进公开脚本。图表可用英文标签，中文论文需术语准确。
- 更新 `docs/AI_HANDOFF.md`、`docs/EXPERIMENT_LOG.md` 的实际状态，保持既定 `EXPERIMENT_PLAN.md`；本文件为一次交接快照，不长期维护重复入口。公开前审核脱敏及使用协议。所有真实结论和数字应回溯原始汇总和版本。

## 12. 文献与官方代码入口

不是新综述，以下为项目既有文献入口及本次读取的官方代码。论文样本、效应、参数、创新差异须读原文；参考文献编号可能错位，以 DOI/出版信息核对。优先阅读：

| 文献 | 入口 | 用途 |
|---|---|---|
| Young et al. 2018 | https://doi.org/10.1038/s41467-018-05892-0 | SuStaIn 原理、亚型与事件阶段 |
| Aksman et al. 2021 | https://doi.org/10.1016/j.softx.2021.100811 | pySuStaIn 软件 |
| Seidlitz et al. 2018 | https://doi.org/10.1016/j.neuron.2017.11.039 | MSN 原理，区分多模态原版与 T1-only |
| Jack et al. 2024 | https://doi.org/10.1002/alz.13859 | AD 生物学定义与临床分期 |
| Estarellas et al. 2024 | https://doi.org/10.1093/braincomms/fcae219 | 多模态及认知联合、缺失处理 |
| Baumeister et al. 2024 | https://doi.org/10.1093/brain/awae118 | 形态与认知变化、复现 |
| Tandon et al. 2025 | https://doi.org/10.3390/ijms26125514 | 解剖分期与 MCI 进展 |
| MSN 综述及其他网络文献 | docs/LITERATURE_MATRIX.md | 区分个体网络方法，查特征与可靠性 |
| pySuStaIn 官方 | https://github.com/ucl-pond/pySuStaIn | 示例、真实接口、CV、新样本后验 |
| FreeSurfer Wiki | https://surfer.nmr.mgh.harvard.edu/fswiki | stats、分区、Freeview 与 QC |

本次读取的项目资料（公开仓库仍可能是缓存或旧版本）：
- https://github.com/Ivian-S/sustain-ad-mci-research/blob/main/docs/AI_HANDOFF.md
- https://github.com/Ivian-S/sustain-ad-mci-research/blob/main/docs/EXPERIMENT_PLAN.md
- https://github.com/Ivian-S/sustain-ad-mci-research/blob/main/docs/EXPERIMENT_LOG.md
- https://github.com/Ivian-S/sustain-ad-mci-research/blob/main/docs/DATA_AUDIT_SUMMARY.md
- https://github.com/Ivian-S/sustain-ad-mci-research/blob/main/docs/LITERATURE_MATRIX.md

本次查看的官方实现：
- https://github.com/ucl-pond/pySuStaIn/blob/master/pySuStaIn/ZscoreSustain.py
- https://github.com/ucl-pond/pySuStaIn/blob/master/pySuStaIn/AbstractSustain.py

官方 master 的接口仅作参考，实际环境可能不同，锁定版本再执行。

## 13. 交接证据与局限

五份同名上传 `shareable_summary.txt` 已重新获取并核对，以内容首行及服务器目录区分：

| 首行标识 | 原服务器相对路径（results/data_audit/ 下） | 关键证据 |
|---|---|---|
| E0.3 FreeSurfer morphology / MSN feasibility probe (PRE-QC) | e0_3_probe/shareable_summary.txt | 20/20，3.61s |
| E0.3 FULL FreeSurfer/MSN extraction (PRE-QC) | e0_3_full/shareable_summary.txt | 5129/5135，41/41 |
| E0.4 PROVISIONAL BASELINES + ACTUAL COGNITIVE VISITS | e0_4/shareable_summary.txt | 1789，19524，实际随访 |
| MODEL READINESS: candidate cohort and morphology/MSN QC (PRE-QC) | model_readiness/shareable_summary.txt | 1669/1227，490/322，MSN核对 |
| E0.5 T1 COVARIATES + MRI VOLUME VISUAL QC (PRE-QC) | e0_5_review/shareable_summary.txt | 1789协变量、39渲染、284.07s |

E0.2 及更早日志部分原附件未恢复，文中历史数值有前序真实终端记录/公开文档依据，Codex 如需精确审计就地读取原文件。2026-12-13 用户五项确认是当前状态的最高时效证据。本次未登录服务器、未改源码或仓库、未执行模型、未人工判读 MRI。实际当前 HEAD、脚本完整内容、依赖、执行权限仍由接手助手现场核实。新增的修复优先级、低秩/冗余分析和正式路线属于方法审查或建议，不是新实验结果。遇到不一致，以真实文件和日志、用户/导师确认的主线为准，不自行补造。

## 14. 可直接交给 Codex 的启动指令

> 请阅读 PROJECT_HANDOFF.md 和 LOCAL_ENV_PRIVATE.md，在服务器已有项目中接手。以2026-12-13状态为准：E0扫描/特征已完成，1789人暂定基线（PRE-QC），四模型共同候选1669，MCI随访候选490/322；M1尚未执行，39例影像尚未人工判读。旧GitHub文档停留在11月20日，不要从头审计。先检查实际 M1 脚本的 diagnosis 重名合并问题及 pySuStaIn 环境，修复必要问题，执行 prepare-only 和真实小规模单亚型 fit。并行推进影像 QC，未观察不能标 pass。直接汇报真实命令、修改、耗时、版本、结果及未完成项，并更新实验日志。新脚本放 scripts，患者级结果放本地忽略目录，不写共享盘、不公开私有数据、不擅自改题或扩大高成本实验。无需再次问我已知路径，优先复用文件。正式四模型必须共用 QC 队列/患者级划分、训练内参考、独立未来结局；阴性结果和失败如实保留。
