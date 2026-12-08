# -*- coding: utf-8 -*-
"""生成《机房硬件定期检查表》空模板：时间、数量、人名等一律留空。"""
import os

try:
    import openpyxl
except ImportError:
    import subprocess, sys
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "openpyxl>=3.1.0"])
    import openpyxl

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import CellIsRule
from openpyxl.worksheet.page import PageMargins
from openpyxl.utils import get_column_letter

OUTPUT = "/Users/zhouchangming/Downloads/python/机房硬件定期检查表.xlsx"
TITLE = "机房硬件定期检查表"


def xl_color(css_hex: str) -> str:
    value = css_hex.removeprefix("#").upper()
    if len(value) != 6:
        raise ValueError(f"Expected #RRGGBB, got: {css_hex}")
    return "FF" + value


XL_BLACK = xl_color("#000000")
XL_WHITE = xl_color("#FFFFFF")
XL_HEAD_BG = xl_color("#F2F2F2")
XL_INPUT_BG = xl_color("#FAFAFA")
XL_CALC_BG = xl_color("#F7F7F7")
XL_BORDER = xl_color("#808080")
XL_LIGHT_BORDER = xl_color("#BFBFBF")
XL_RED_BG = xl_color("#FFC7CE")
XL_RED_TX = xl_color("#9C0006")
XL_GREEN_BG = xl_color("#C6EFCE")
XL_GREEN_TX = xl_color("#006100")
XL_MUTED = xl_color("#595959")

thin = Side(style="thin", color=XL_LIGHT_BORDER)
medium = Side(style="medium", color=XL_BORDER)
box_thin = Border(left=thin, right=thin, top=thin, bottom=thin)
box_medium = Border(left=medium, right=medium, top=medium, bottom=medium)

F_TITLE = Font(size=16, bold=True, color=XL_BLACK)
F_SUB = Font(size=10, color=XL_MUTED)
F_LABEL = Font(size=10, bold=True, color=XL_BLACK)
F_HEAD = Font(size=10, bold=True, color=XL_BLACK)
F_BODY = Font(size=10, color=XL_BLACK)
F_NOTE = Font(size=9, color=XL_MUTED)

FILL_HEAD = PatternFill("solid", fgColor=XL_HEAD_BG)
FILL_INPUT = PatternFill("solid", fgColor=XL_INPUT_BG)
FILL_CALC = PatternFill("solid", fgColor=XL_CALC_BG)
FILL_RED = PatternFill("solid", fgColor=XL_RED_BG)
FILL_GREEN = PatternFill("solid", fgColor=XL_GREEN_BG)

A_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
A_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
A_RIGHT = Alignment(horizontal="right", vertical="center")

DATE_FMT = "yyyy-mm-dd hh:mm"
DATE_ONLY_FMT = "yyyy-mm-dd"


def set_cell(ws, addr, value=None, font=F_BODY, fill=None, align=A_LEFT,
             border=box_thin, numfmt=None):
    c = ws[addr]
    if value is not None:
        c.value = value
    c.font = font
    c.alignment = align
    c.border = border
    if fill is not None:
        c.fill = fill
    if numfmt is not None:
        c.number_format = numfmt
    return c


def paint_range(ws, rng, font=None, fill=None, align=None, border=None, numfmt=None):
    for row in ws[rng]:
        for c in row:
            if font:
                c.font = font
            if fill:
                c.fill = fill
            if align:
                c.alignment = align
            if border:
                c.border = border
            if numfmt:
                c.number_format = numfmt


def add_list(ws, dv_range, options, prompt="请从下拉列表中选择"):
    dv = DataValidation(type="list", formula1='"' + ",".join(options) + '"',
                        allow_blank=True, showDropDown=False)
    dv.error = "只能选择下拉列表中的选项"
    dv.errorTitle = "输入不符合要求"
    dv.prompt = prompt
    dv.promptTitle = "填写提示"
    ws.add_data_validation(dv)
    dv.add(dv_range)


wb = Workbook()
wb.properties.title = TITLE
wb.properties.subject = "大学计算机机房硬件定期盘点空模板"
wb.properties.creator = "信息服务中心"

# ---------------------------------------------------------------- Sheet 1 检查单
ws = wb.active
ws.title = "检查单"
ws.sheet_properties.tabColor = XL_WHITE

widths = {"A": 7, "B": 34, "C": 12, "D": 12, "E": 9, "F": 10,
          "G": 32, "H": 15, "I": 32, "J": 14}
for col, w in widths.items():
    ws.column_dimensions[col].width = w

# 锚点：1 标题 / 2 说明 / 3-6 抬头信息 / 7 空 / 8 口径 / 9 表头 / 10-21 明细 / 22 处置 / 23 结论
ws.merge_cells("A1:J1")
set_cell(ws, "A1", "计算机机房硬件定期检查单", F_TITLE, None, A_CENTER, Border(bottom=medium))
ws.row_dimensions[1].height = 30

ws.merge_cells("A2:J2")
set_cell(ws, "A2", "信息服务中心　|　一个机房一张单　|　主检人与复核人须同时到场、分别签字　|　时间数量等一律现场填写",
         F_SUB, None, A_CENTER, Border(bottom=thin))

info_rows = [
    (3, "检查单号", "机房编号", "检查类型"),
    (4, "计划检查时间", "实际检查时间", "上次检查时间"),
    (5, "主检人（责任人 A）", "复核人（责任人 B）", "检查周期"),
    (6, "主检签字", "复核签字", "本次异常项数"),
]
for r, l1, l2, l3 in info_rows:
    ws.row_dimensions[r].height = 24
    for label_col in ("A", "D", "G"):
        set_cell(ws, f"{label_col}{r}", None, F_LABEL, FILL_HEAD, A_CENTER)
    set_cell(ws, f"A{r}", {"A": l1}[ "A" ], F_LABEL, FILL_HEAD, A_CENTER)
    set_cell(ws, f"D{r}", l2, F_LABEL, FILL_HEAD, A_CENTER)
    set_cell(ws, f"G{r}", l3, F_LABEL, FILL_HEAD, A_CENTER)
    for merge_rng, anchor in ((f"B{r}:C{r}", f"B{r}"), (f"E{r}:F{r}", f"E{r}"), (f"H{r}:J{r}", f"H{r}")):
        ws.merge_cells(merge_rng)
        paint_range(ws, merge_rng, font=F_BODY, fill=FILL_INPUT, align=A_LEFT, border=box_thin)
        set_cell(ws, anchor, None, F_BODY, FILL_INPUT, A_LEFT)

for addr in ("B4", "E4", "H4", "J21"):
    ws[addr].number_format = DATE_FMT
for addr in ("B4", "E4", "H4"):
    ws[addr].number_format = DATE_FMT

set_cell(ws, "H6", None, F_BODY, FILL_INPUT, A_CENTER, numfmt="0")

add_list(ws, "H3", ["常规全盘", "月度抽查", "封校/开学专项", "异常复检"])
add_list(ws, "H5", ["每月一次", "每两个月一次", "专项检查"])

ws.merge_cells("A8:J8")
set_cell(ws, "A8",
         "填写口径：台账应有 / 实盘按件数填写，差异＝实盘－台账应有（负数即少了）；异常情况须写明机位号、资产编号与照片编号；状态类检查项在 G 栏文字说明。",
         F_NOTE, None, A_LEFT, Border(bottom=thin))

headers = ["序号", "检查内容", "台账应有", "实盘", "差异", "结果",
           "异常情况记录（机位号 / 资产编号 / 照片编号）", "异常类型", "处置与跟进", "闭环日期"]
for i, h in enumerate(headers, start=1):
    c = set_cell(ws, f"{get_column_letter(i)}9", h, F_HEAD, FILL_HEAD, A_CENTER, box_medium)
ws.row_dimensions[9].height = 34

items = [
    "主机整机数量、机箱锁具是否完好",
    "防拆封签、资产标签完好数量",
    "资产编号 / 序列号与台账逐台核对",
    "硬盘 / SSD 数量与序列号",
    "内存条型号、容量、条数（抽查开箱）",
    "CPU / 显卡（抽查开箱机位）",
    "显示器数量与资产标签",
    "键盘数量",
    "鼠标数量",
    "网线、电源适配器等易携附件",
    "交换机 / 机柜 / 投影等公共设备",
    "门窗、门禁、监控、机箱钥匙状态",
]
DATA_START, DATA_END = 10, 21
for idx, text in enumerate(items):
    r = DATA_START + idx
    set_cell(ws, f"A{r}", idx + 1, F_BODY, None, A_CENTER)
    set_cell(ws, f"B{r}", text, F_BODY, None, A_LEFT)
    for col in "CD":
        set_cell(ws, f"{col}{r}", None, F_BODY, FILL_INPUT, A_CENTER, numfmt="0")
    set_cell(ws, f"E{r}", None, F_BODY, FILL_INPUT, A_CENTER, numfmt="0")
    for col in "FGHI":
        set_cell(ws, f"{col}{r}", None, F_BODY, FILL_INPUT, A_LEFT)
    set_cell(ws, f"J{r}", None, F_BODY, FILL_INPUT, A_CENTER, numfmt=DATE_ONLY_FMT)

add_list(ws, f"F{DATA_START}:F{DATA_END}", ["正常", "异常"])
add_list(ws, f"H{DATA_START}:H{DATA_END}",
         ["缺失", "数量不符", "序列号不符", "封签破损", "外观损坏", "无法开机", "其他"])

ws.conditional_formatting.add(
    f"F{DATA_START}:F{DATA_END}",
    CellIsRule(operator="equal", formula=['"异常"'], fill=FILL_RED,
               font=Font(size=10, bold=True, color=XL_RED_TX)))
ws.conditional_formatting.add(
    f"E{DATA_START}:E{DATA_END}",
    CellIsRule(operator="lessThan", formula=["0"], font=Font(size=10, bold=True, color=XL_RED_TX)))

ws.merge_cells("A22:J22")
set_cell(ws, "A22",
         "异常处置：当场拍照并编号，24 小时内报保卫处及中心负责人，3 个工作日内复检并填写闭环日期。本单一式两份：机房留存、中心归档。",
         F_NOTE, None, A_LEFT, Border(top=medium))
ws.merge_cells("A23:C23")
set_cell(ws, "A23", "检查结论", F_LABEL, FILL_HEAD, A_CENTER)
ws.merge_cells("D23:J23")
set_cell(ws, "D23", None, F_BODY, FILL_INPUT, A_LEFT)
add_list(ws, "D23", ["全部正常", "有异常待处理", "已闭环"])

ws.freeze_panes = "A10"
ws.page_setup.orientation = "landscape"
ws.page_setup.paperSize = ws.PAPERSIZE_A4
ws.page_setup.fitToWidth = 1
ws.page_setup.fitToHeight = 1
ws.sheet_properties.pageSetUpPr.fitToPage = True
ws.print_options.horizontalCentered = True
ws.print_area = "A1:J23"
ws.page_margins = PageMargins(left=0.25, right=0.25, top=0.4, bottom=0.4, header=0.15, footer=0.15)
ws.oddFooter.center.text = "第 &P 页 / 共 &N 页"

# ---------------------------------------------------------------- Sheet 2 检查计划台账
p = wb.create_sheet("检查计划台账")
p_widths = {"A": 7, "B": 16, "C": 21, "D": 21, "E": 15, "F": 14,
            "G": 14, "H": 13, "I": 11, "J": 34}
for col, w in p_widths.items():
    p.column_dimensions[col].width = w

p.merge_cells("A1:J1")
set_cell(p, "A1", "机房硬件检查计划与执行台账", F_TITLE, None, A_CENTER, Border(bottom=medium))
p.row_dimensions[1].height = 30
p.merge_cells("A2:J2")
set_cell(p, "A2",
         "周期二选一：每月一次填 12 行；每两个月一次填 6 行。所有时间留空、现场填写；计划与实际不一致视为漏检，须在备注说明。",
         F_SUB, None, A_LEFT, Border(bottom=thin))

p_headers = ["批次", "周期方案", "计划检查时间", "实际检查时间", "机房编号",
             "主检人", "复核人", "完成状态", "异常项数", "备注"]
for i, h in enumerate(p_headers, start=1):
    set_cell(p, f"{get_column_letter(i)}3", h, F_HEAD, FILL_HEAD, A_CENTER, box_medium)
p.row_dimensions[3].height = 28

PLAN_START, PLAN_END = 4, 15
for idx in range(12):
    r = PLAN_START + idx
    set_cell(p, f"A{r}", idx + 1, F_BODY, None, A_CENTER, numfmt="0")
    for col in "BCDEFGHIJ":
        set_cell(p, f"{col}{r}", None, F_BODY, FILL_INPUT, A_LEFT)
    for col in "CD":
        p[f"{col}{r}"].number_format = DATE_FMT
        p[f"{col}{r}"].alignment = A_CENTER
    p[f"I{r}"].number_format = "0"
    p[f"I{r}"].alignment = A_CENTER

add_list(p, f"B{PLAN_START}:B{PLAN_END}", ["每月一次", "每两个月一次", "专项检查"])
add_list(p, f"H{PLAN_START}:H{PLAN_END}", ["未开始", "已完成", "延期", "漏检"])
p.conditional_formatting.add(
    f"H{PLAN_START}:H{PLAN_END}",
    CellIsRule(operator="equal", formula=['"已完成"'], fill=FILL_GREEN,
               font=Font(size=10, color=XL_GREEN_TX)))
p.conditional_formatting.add(
    f"H{PLAN_START}:H{PLAN_END}",
    CellIsRule(operator="equal", formula=['"漏检"'], fill=FILL_RED,
               font=Font(size=10, bold=True, color=XL_RED_TX)))

p.freeze_panes = "A4"
p.auto_filter.ref = f"A3:J{PLAN_END}"
p.page_setup.orientation = "landscape"
p.page_setup.paperSize = p.PAPERSIZE_A4
p.page_setup.fitToWidth = 1
p.sheet_properties.pageSetUpPr.fitToPage = True
p.print_area = f"A1:J{PLAN_END}"

# ---------------------------------------------------------------- Sheet 3 异常台账
e = wb.create_sheet("异常台账")
e_widths = {"A": 12, "B": 19, "C": 16, "D": 13, "E": 14, "F": 17, "G": 15,
            "H": 14, "I": 34, "J": 8, "K": 14, "L": 20, "M": 34, "N": 14,
            "O": 14, "P": 13}
for col, w in e_widths.items():
    e.column_dimensions[col].width = w

e.merge_cells("A1:P1")
set_cell(e, "A1", "机房硬件异常台账（跨次累计）", F_TITLE, None, A_CENTER, Border(bottom=medium))
e.row_dimensions[1].height = 30
e.merge_cells("A2:P2")
set_cell(e, "A2", "每次检查发现的异常都抄录到此表，一行一条；时间留空现场填写；行数不足时插入新行并向下复制格式。",
         F_SUB, None, A_LEFT, Border(bottom=thin))

e_headers = ["异常编号", "发现时间", "检查单号", "机房编号", "机位/位置", "资产编号",
             "设备名称", "异常类型", "异常描述", "数量", "照片编号", "上报对象与时间",
             "处置措施", "跟进责任人", "闭环日期", "复检结果"]
for i, h in enumerate(e_headers, start=1):
    set_cell(e, f"{get_column_letter(i)}3", h, F_HEAD, FILL_HEAD, A_CENTER, box_medium)
e.row_dimensions[3].height = 28

EX_START, EX_END = 4, 8
for r in range(EX_START, EX_END + 1):
    for i in range(1, 17):
        col = get_column_letter(i)
        c = set_cell(e, f"{col}{r}", None, F_BODY, FILL_INPUT, A_LEFT)
        if col in ("B", "L"):
            c.number_format = DATE_FMT
        elif col == "O":
            c.number_format = DATE_ONLY_FMT
        elif col == "J":
            c.number_format = "0"
            c.alignment = A_CENTER

add_list(e, f"H{EX_START}:H{EX_END}",
         ["缺失", "数量不符", "序列号不符", "封签破损", "外观损坏", "无法开机", "其他"])
add_list(e, f"P{EX_START}:P{EX_END}", ["未复检", "已闭环", "仍异常"])
e.conditional_formatting.add(
    f"P{EX_START}:P{EX_END}",
    CellIsRule(operator="equal", formula=['"仍异常"'], fill=FILL_RED,
               font=Font(size=10, bold=True, color=XL_RED_TX)))

e.freeze_panes = "B4"
e.auto_filter.ref = f"A3:P{EX_END}"
e.page_setup.orientation = "landscape"
e.page_setup.paperSize = e.PAPERSIZE_A4
e.page_setup.fitToWidth = 1
e.sheet_properties.pageSetUpPr.fitToPage = True

# ---------------------------------------------------------------- Sheet 4 填写说明
s = wb.create_sheet("填写说明")
s.column_dimensions["A"].width = 24
s.column_dimensions["B"].width = 96
s.merge_cells("A1:B1")
set_cell(s, "A1", "填写说明与周期建议", F_TITLE, None, A_CENTER, Border(bottom=medium))
s.row_dimensions[1].height = 30
set_cell(s, "A2", "项目", F_HEAD, FILL_HEAD, A_CENTER, box_medium)
set_cell(s, "B2", "说明", F_HEAD, FILL_HEAD, A_CENTER, box_medium)

notes = [
    ("检查周期怎么定", "在「检查单」H5 和「检查计划台账」B 列选择：每月一次 或 每两个月一次，二选一即可。已经发生过失窃，建议先按每月一次连查三次；连续三次无异常，再放宽到每两个月一次。两种周期用同一套表，不需要改格式。"),
    ("额外加查的时机", "寒暑假封校前、开学前、以及发现异常后的 3 个工作日内各加一次专项检查，不占常规次数；在「检查单」H3 选「封校/开学专项」或「异常复检」。"),
    ("时间为什么留空", "本模板不预填任何日期：计划检查时间提前填、实际检查时间现场填、上次检查时间从上一次单据抄过来。计划与实际对不上就说明漏检，要在备注写原因；上次检查时间能圈出失窃发生在哪段时间，调门禁和监控时不用盲翻。"),
    ("两个责任人", "主检人（责任人 A）负责点数、开箱、逐项记录；复核人（责任人 B）负责复点、对着台账核一遍、确认签字。两人必须同时到场、分别签字，不能由一人代签。这样既防数错，也避免一个人既盘点又上报。"),
    ("台账应有 / 实盘 / 差异", "台账应有按资产台账的件数填，实盘按现场数出来的件数填，差异＝实盘－台账应有，手工填写；填成负数该格会自动标红，就是少了。本表为纯空模板、不带公式，打印或用任何预览器打开都不会出现空白格。门窗、监控等非计数项可不填数量，直接在 G 栏写「完好 / 异常 + 说明」。"),
    ("资产编号与序列号", "最关键的一栏。只数数量会被「用旧件换走新件」或「从 A 机房挪到 B 机房」糊弄过去；内存、硬盘、CPU 这类能拆的件要登记序列号，逐台对台账，序列号不一致按异常处理。"),
    ("结果 / 异常类型", "F 栏选正常或异常；异常时 H 栏必须选一个类型：缺失、数量不符、序列号不符、封签破损、外观损坏、无法开机、其他。选中「异常」该行会自动标红。"),
    ("异常情况记录怎么写", "一行写清：机位号 + 资产编号 + 现场照片编号，例：37 号机 ZC-402-037 硬盘缺失，机箱封签破损，照片 P-001~003。后续报保卫处、走资产报损、追责都靠这条记录。"),
    ("处置与跟进 / 闭环日期", "写明上报对象、调阅监控或门禁的时间范围、由谁补装或报修、几号前完成；处理完在 J 栏填闭环日期。异常不闭环等于没查。"),
    ("异常上报时限", "发现异常当场拍照编号，24 小时内报保卫处及中心负责人，3 个工作日内复检；同时把这条异常抄进「异常台账」，方便每学期统计哪类硬件最容易被拿走。"),
    ("打印与归档", "「检查单」已设为 A4 横向一页打印。建议每次检查前打印空白单，现场手写，签完字一份机房留存、一份中心归档；电子版按「检查单号」命名保存。"),
]
for i, (k, v) in enumerate(notes, start=3):
    set_cell(s, f"A{i}", k, F_LABEL, FILL_HEAD, A_LEFT)
    set_cell(s, f"B{i}", v, F_BODY, None, A_LEFT)
    s.row_dimensions[i].height = 46
s.freeze_panes = "A3"
s.page_setup.orientation = "landscape"
s.page_setup.paperSize = s.PAPERSIZE_A4
s.page_setup.fitToWidth = 1
s.sheet_properties.pageSetUpPr.fitToPage = True

wb.active = 0
wb.save(OUTPUT)
print("saved:", OUTPUT, "sheets:", wb.sheetnames)
