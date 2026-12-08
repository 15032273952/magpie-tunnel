# -*- coding: utf-8 -*-
"""单页 A4 打印版检查单：无异常处置流程、无任何预填日期，纯手写/空表。"""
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

OUTPUT = "/Users/zhouchangming/Downloads/python/机房硬件定期检查表_打印版.xlsx"
TITLE = "机房硬件定期检查表（打印版）"


def xl_color(css_hex: str) -> str:
    value = css_hex.removeprefix("#").upper()
    if len(value) != 6:
        raise ValueError(f"Expected #RRGGBB, got: {css_hex}")
    return "FF" + value


XL_BLACK = xl_color("#000000")
XL_WHITE = xl_color("#FFFFFF")
XL_HEAD_BG = xl_color("#F2F2F2")
XL_LABEL_BG = xl_color("#F7F7F7")
XL_BORDER = xl_color("#595959")
XL_LIGHT_BORDER = xl_color("#BFBFBF")
XL_RED_BG = xl_color("#FFC7CE")
XL_RED_TX = xl_color("#9C0006")
XL_MUTED = xl_color("#595959")

medium = Side(style="medium", color=XL_BORDER)
thin = Side(style="thin", color=XL_LIGHT_BORDER)
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
HEAD_BOX = Border(left=thin, right=thin, top=medium, bottom=medium)

F_TITLE = Font(size=16, bold=True, color=XL_BLACK)
F_SUB = Font(size=10, color=XL_MUTED)
F_LINE = Font(size=11, color=XL_BLACK)
F_NOTE = Font(size=9, color=XL_MUTED)
F_HEAD = Font(size=10, bold=True, color=XL_BLACK)
F_BODY = Font(size=10, color=XL_BLACK)

FILL_HEAD = PatternFill("solid", fgColor=XL_HEAD_BG)
FILL_LABEL = PatternFill("solid", fgColor=XL_LABEL_BG)
FILL_RED = PatternFill("solid", fgColor=XL_RED_BG)

A_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=False)
A_WRAP = Alignment(horizontal="left", vertical="center", wrap_text=True)
A_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def put(ws, addr, value=None, font=F_BODY, fill=None, align=A_LEFT, border=BOX):
    c = ws[addr]
    if value is not None:
        c.value = value
    c.font = font
    c.alignment = align
    c.border = border
    if fill is not None:
        c.fill = fill
    return c


def merge_line(ws, row, text, font=F_LINE, fill=None, height=26, border=BOX, align=A_LEFT):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
    for col in range(1, 9):
        c = ws.cell(row=row, column=col)
        c.border = border
        if fill is not None:
            c.fill = fill
    put(ws, f"A{row}", text, font, fill, align, border)
    ws.row_dimensions[row].height = height


wb = Workbook()
wb.properties.title = TITLE
wb.properties.subject = "大学计算机机房硬件定期检查单（可打印单页）"
wb.properties.creator = "信息服务中心"
ws = wb.active
ws.title = "检查单"

widths = {"A": 7, "B": 34, "C": 11, "D": 11, "E": 9, "F": 15, "G": 38, "H": 17}
for col, w in widths.items():
    ws.column_dimensions[col].width = w

# 1 标题 / 2 副标题 / 3-6 手写抬头 / 7 空 / 8 口径 / 9 表头 / 10-21 明细 / 22 备注 / 23 归档
merge_line(ws, 1, "计算机机房硬件定期检查单", F_TITLE, None, 34,
           Border(bottom=medium), A_CENTER)
merge_line(ws, 2,
           "信息服务中心　|　一个机房一张单　|　主检人与复核人须同时到场、分别签字",
           F_SUB, None, 20, Border(bottom=thin), A_CENTER)

merge_line(ws, 3,
           "检查单号：____________　　机房编号：____________　　检查类型：□ 常规全盘　□ 月度抽查　□ 专项",
           F_LINE, None, 25)
merge_line(ws, 4,
           "计划检查时间：____________　　实际检查时间：____________　　上次检查时间：____________",
           F_LINE, None, 25)
merge_line(ws, 5,
           "主检人（责任人 A）：____________　　复核人（责任人 B）：____________　　检查周期：□ 每月一次　□ 每两个月一次",
           F_LINE, None, 25)
merge_line(ws, 6,
           "主检签字：____________　　复核签字：____________　　本次异常项数：________",
           F_LINE, None, 25)
ws.row_dimensions[7].height = 7
merge_line(ws, 8,
           "填写口径：台账应有 / 实盘按件数填写，差异＝实盘－台账应有（负数即少了）；异常情况须写明机位号、资产编号与照片编号；状态类检查项在 G 栏文字说明。",
           F_NOTE, None, 24, Border(bottom=thin), A_WRAP)

headers = ["序号", "检查内容", "台账应有", "实盘", "差异",
           "结果\n□正常 □异常", "异常情况记录\n（机位号 / 资产编号 / 照片编号）", "异常类型"]
for i, h in enumerate(headers, start=1):
    put(ws, f"{get_column_letter(i)}9", h, F_HEAD, FILL_HEAD, A_CENTER, HEAD_BOX)
ws.row_dimensions[9].height = 38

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
    ws.row_dimensions[r].height = 25
    put(ws, f"A{r}", idx + 1, F_BODY, None, A_CENTER)
    put(ws, f"B{r}", text, F_BODY, None, A_WRAP)
    for col in "CDEFGH":
        put(ws, f"{col}{r}", None, F_BODY, None, A_WRAP)
    for col in "CDE":
        ws[f"{col}{r}"].number_format = "0"

dv_result = DataValidation(type="list", formula1='"正常,异常"', allow_blank=True)
ws.add_data_validation(dv_result)
dv_result.add(f"F{DATA_START}:F{DATA_END}")

dv_type = DataValidation(type="list",
                         formula1='"缺失,数量不符,序列号不符,封签破损,外观损坏,无法开机,其他"',
                         allow_blank=True)
ws.add_data_validation(dv_type)
dv_type.add(f"H{DATA_START}:H{DATA_END}")

ws.conditional_formatting.add(
    f"F{DATA_START}:F{DATA_END}",
    CellIsRule(operator="equal", formula=['"异常"'], fill=FILL_RED,
               font=Font(size=10, bold=True, color=XL_RED_TX)))
ws.conditional_formatting.add(
    f"E{DATA_START}:E{DATA_END}",
    CellIsRule(operator="lessThan", formula=["0"],
               font=Font(size=10, bold=True, color=XL_RED_TX)))

ws.merge_cells("A22:B22")
put(ws, "A22", "备注（手写补充说明）", F_BODY, FILL_LABEL, A_CENTER)
ws["B22"].border = BOX
ws["B22"].fill = FILL_LABEL
ws.merge_cells("C22:H22")
put(ws, "C22", None, F_BODY, None, A_LEFT)
for col in "DEFGH":
    ws[f"{col}22"].border = BOX
ws.row_dimensions[22].height = 28
merge_line(ws, 23,
           "本单一式两份：机房留存一份、信息服务中心归档一份。",
           F_NOTE, None, 20, Border(top=medium), A_CENTER)

# 打印：A4 横向、一页、黑白友好、无屏幕专用底色
ws.page_setup.orientation = "landscape"
ws.page_setup.paperSize = ws.PAPERSIZE_A4
ws.page_setup.fitToWidth = 1
ws.page_setup.fitToHeight = 1
ws.sheet_properties.pageSetUpPr.fitToPage = True
ws.print_options.horizontalCentered = True
ws.print_area = "A1:H23"
ws.page_margins = PageMargins(left=0.3, right=0.3, top=0.35, bottom=0.35,
                              header=0.15, footer=0.2)
ws.oddFooter.left.text = "信息服务中心 · 机房硬件检查"
ws.oddFooter.center.text = "第 &P 页 / 共 &N 页"
ws.sheet_view.showGridLines = False

wb.save(OUTPUT)
print("saved:", OUTPUT, "| sheets:", wb.sheetnames, "| print_area:", ws.print_area)
