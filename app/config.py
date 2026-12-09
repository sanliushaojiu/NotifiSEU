# -*- coding: utf-8 -*-
"""晓事 SEU 全局配置：数据源、路径、词表。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = Path(os.environ.get("XIAOSHI_DB") or (DATA_DIR / "seu_notices.sqlite"))
SNAPSHOT_PATH = DATA_DIR / "demo_snapshot.sqlite"

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 XiaoshiSEU/1.0")

# 每个来源：kind 决定列表解析器
SOURCES = [
    dict(id="jwc", name="教务处", dept="东南大学教务处", homepage="https://jwc.seu.edu.cn/",
         category="教务", kind="jwc_home", list_url="https://jwc.seu.edu.cn/", limit_pages=1),
    dict(id="jwc_list", name="教务处·教学信息", dept="东南大学教务处", homepage="https://jwc.seu.edu.cn/jsgl2/list.htm",
         category="教务", kind="webplus", list_url="https://jwc.seu.edu.cn/jsgl2/list.htm", limit_pages=6),
    dict(id="xsc_64952", name="学工处·通知公告", dept="东南大学学生工作处", homepage="https://xsc.seu.edu.cn/64952/list.htm",
         category="学工", kind="webplus", list_url="https://xsc.seu.edu.cn/64952/list.htm", limit_pages=4),
    dict(id="xsc_65035", name="学工处·资助育人", dept="东南大学学生工作处", homepage="https://xsc.seu.edu.cn/65035/list.htm",
         category="奖助", kind="webplus", list_url="https://xsc.seu.edu.cn/65035/list.htm", limit_pages=3),
    dict(id="zwc_60881", name="总务处·通知公告", dept="东南大学总务处", homepage="https://zwc.seu.edu.cn/60881/list.htm",
         category="后勤", kind="webplus", list_url="https://zwc.seu.edu.cn/60881/list.htm", limit_pages=4),
    dict(id="zwc_60882", name="总务处·服务指南", dept="东南大学总务处", homepage="https://zwc.seu.edu.cn/60882/list.htm",
         category="后勤", kind="webplus", list_url="https://zwc.seu.edu.cn/60882/list.htm", limit_pages=2),
    dict(id="bwc", name="保卫处·通知公告", dept="东南大学保卫处", homepage="https://bwc.seu.edu.cn/3036/list.htm",
         category="安全", kind="webplus", list_url="https://bwc.seu.edu.cn/3036/list.htm", limit_pages=4),
    dict(id="hospital", name="校医院·通知公告", dept="东南大学医院", homepage="https://hospital.seu.edu.cn/3927/list.htm",
         category="健康", kind="webplus", list_url="https://hospital.seu.edu.cn/3927/list.htm", limit_pages=3),
    dict(id="lib_news", name="图书馆·新闻公告", dept="东南大学图书馆", homepage="https://lib.seu.edu.cn/list.php?fid=263",
         category="图书馆", kind="lib", list_url="https://lib.seu.edu.cn/list.php?fid=263", limit_pages=3),
    dict(id="nic", name="网络与信息中心", dept="东南大学网络与信息中心", homepage="https://nic.seu.edu.cn/index/tzgg.htm",
         category="网络", kind="nic", list_url="https://nic.seu.edu.cn/index/tzgg.htm", limit_pages=4),
]

SOURCE_BY_ID = {s["id"]: s for s in SOURCES}

CATEGORIES = ["教务", "考试", "学工", "奖助", "后勤", "安全", "健康", "网络", "图书馆", "讲座",
              "就业", "竞赛", "国际交流", "人事", "校内动态", "其他"]

# 部门党务/工会/接待类动态：与学生日常无关，默认不出现在首页
CAMPUS_NEWS_WORDS = ["党建", "党委", "党支部", "党工委", "工会", "民主生活会", "送岗仪式", "调研",
                     "座谈", "锦旗", "感谢信", "团建", "党日", "观摩", "惠卖", "亲子", "幼儿园",
                     "教师节", "老干部", "离退休", "关工委", "例会", "党课", "廉政", "表彰大会",
                     "揭牌", "签约仪式", "顺利举行", "圆满落幕", "圆满结束", "来访", "共话",
                     "咨询会", "系列活动", "爱国主义", "宣讲团", "获奖喜报", "媒体报道",
                     "意识形态", "中国式现代化", "深化改革", "理论学习", "凝心聚力", "启新程",
                     "荣获佳绩", "圆满举办", "喜讯", "荣获"]

CATEGORY_KEYWORDS = {
    "考试": ["考试", "考场", "考务", "补考", "缓考", "重修", "四六级", "CET", "考研", "期末考", "监考", "准考证"],
    "教务": ["选课", "培养方案", "学分", "成绩", "学籍", "转专业", "辅修", "毕业", "学位", "教学", "课程",
             "MOOC", "教材", "评教", "教室", "导师", "分流", "微专业", "自习室", "智慧教室", "学业", "开课",
             "教学信息", "实践教学", "毕业设计", "论文", "学籍异动"],
    "奖助": ["奖学金", "助学金", "助学贷款", "困难生", "资助", "评优", "评奖", "综合测评", "勤工助学",
             "补助", "国奖", "励志", "绿色通道", "困难认定"],
    "就业": ["招聘", "就业", "实习", "双选", "宣讲会", "春招", "秋招", "求职", "生涯", "简历", "offer",
             "三方协议", "选调生", "基层就业"],
    "学工": ["辅导员", "班级", "宿舍", "学风", "心理", "党建", "团员", "团日", "社会实践", "志愿服务",
             "军训", "评优", "学生干部", "班主任", "班会", "主题教育"],
    "后勤": ["食堂", "校车", "班车", "水电", "停水", "停电", "维修", "宿舍", "浴室", "快递", "空调",
             "供暖", "物业", "餐饮", "封路", "修剪", "占道", "非机动车", "机动车", "饮食", "美食",
             "租赁", "住房", "通行", "后勤", "校庆", "绿化", "校园环境", "修缮", "施工", "垃圾",
             "食堂营业", "就餐", "洗衣", "热水"],
    "安全": ["安全", "保卫", "消防", "防诈", "诈骗", "门禁", "交通", "管制", "演练", "治安", "防盗",
             "应急", "违章", "电动车", "充电", "应急疏散", "报警"],
    "健康": ["医院", "门诊", "体检", "疫苗", "医保", "就诊", "健康", "传染病", "发热", "心理门诊",
             "独生子女", "奖励金", "口腔", "献血", "急救", "公费医疗", "报销"],
    "网络": ["网络", "校园网", "VPN", "邮箱", "一卡通", "信息化", "系统维护", "故障", "账号", "认证",
             "网络维护", "正版软件", "统一身份", "校园卡", "无线网"],
    "图书馆": ["图书馆", "借阅", "馆藏", "数据库", "查收查引", "研修间", "闭馆", "开放时间",
               "资料室", "阅览", "馆内", "文献", "查重", "馆际互借"],
    "讲座": ["讲座", "报告会", "论坛", "沙龙", "学术报告", "预告", "工作坊", "研讨会", "面对面",
             "学术活动", "学术讲座", "名家", "讲堂", "分享会"],
    "竞赛": ["竞赛", "大赛", "比赛", "挑战赛", "蓝桥杯", "数学建模", "程序设计", "机器人", "SRTP",
             "大创", "创新创业", "获奖", "选拔赛", "国赛", "省赛", "作品征集", "赛道", "决赛",
             "创新创业训练", "学科竞赛"],
    "国际交流": ["国际交流", "交换生", "访学", "留学", "CSC", "联合培养", "海外", "境外", "出国",
                 "暑期学校", "学分互认", "外方", "合作奖学金", "剑桥", "牛津", "巴黎", "亚琛",
                 "慕尼黑", "东京", "早稻田", "京都", "新加坡", "香港", "台湾", "北美", "欧洲",
                 "澳洲", "交流学习", "双学位", "OPP", "TELECOM", "国际组织"],
    "人事": ["招聘", "岗位", "人才", "师资", "职称", "聘任", "博士后", "教职工", "公开招聘",
             "拟推荐", "产业教授", "人才引进", "考核"],
}


AUDIENCE_RULES = [
    ("本科生", ["本科生", "本科", "全体学生", "全校学生", "同学们"]),
    ("研究生", ["研究生", "硕士", "博士"]),
    ("新生", ["新生", "大一", "入学"]),
    ("毕业生", ["毕业生", "毕业班", "应届"]),
]

CAMPUS_WORDS = {
    "九龙湖": ["九龙湖"],
    "四牌楼": ["四牌楼"],
    "丁家桥": ["丁家桥"],
    "无锡": ["无锡校区", "无锡分校"],
    "苏州": ["苏州校区", "苏州分校"],
}

DEADLINE_HINTS = ["截止", "前", "之前", "报名", "申请", "提交", "报送", "办理", "申报", "确认", "缴费", "领取", "登记",
                  "公示期", "公示时间", "公示日期"]
ACTION_TRIGGERS = ["请", "需", "须", "应", "务必", "及时"]
