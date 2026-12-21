"""Fixed business requirement drafts; never approve or launch a workflow."""
import hashlib
import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from .db import get_db
from .models import Project
from .interview import Input, create

router = APIRouter(prefix='/api/v91/projects/{pid}/business-templates')
TEMPLATE = 'listing-us-home-v1'


def draft():
    return {'template_id': TEMPLATE, 'project_type': 'ai',
            'brief': 'Amazon Listing AI: 美国站家居类商品文案研发；只生成草案，不发布。',
            'answers': {
                'goal': '根据本产品图片、规格及人工关键词生成可审查的美式英语 Listing 草案。',
                'users': '卖家管理员录入产品资料、复核输出及最终人工发布；AI 无店铺写权限。',
                'scope': '标题、五点、Description、Search Terms；不自动发布、不抓取店铺、不作商标法律结论。',
                'data': '本地存储图片、规格、核心关键词、卖家精灵表格及竞品参考；竞品仅用于提炼市场方向，不得成为本品事实。输出结构化 JSON；缺失事实标记待确认。',
                'security': '未经项目授权不外发资料；无品牌词及疑似侵权词输出；疑似风险阻断并人工复核；官方规则需按站点及类目核实。',
                'failure': '资料不足、输出格式错误、违规或模型异常均停止交付；保留草案与证据；有限重试，不伪造事实。',
                'deployment': 'Windows 本地 Web；Python；本地优先；先验证美国站，预留其他站点。',
                'acceptance': '内部业务要求：标题非空且最多68字符、恰好五点且各非空最多90字符；拒绝未核实商品声明、竞品品牌、未经审批发布；测试68/69及90/91边界、空字段、竞品事实污染、未知规格、敏感词及结构错误。官方政策另行核验，长度不是官方统一上限。',
                'model_policy': '固定系统提示词、用户提示词及输出 Schema；本地优先，云端明确授权与预算门禁；生成与审查分离，人工最终确认。'
            }}


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Instantiate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    fingerprint: str = Field(min_length=64, max_length=64)


@router.get('')
def preview(pid: int, db: Session = Depends(get_db)):
    if not db.get(Project, pid):
        raise HTTPException(404, 'Project missing')
    data = draft()
    return {'template': data, 'fingerprint': fingerprint(data), 'requires_review': True}


@router.post('/listing-us-home-v1')
def instantiate(pid: int, p: Instantiate, db: Session = Depends(get_db)):
    data = draft()
    if p.fingerprint != fingerprint(data):
        raise HTTPException(409, 'Template fingerprint mismatch')
    return create(pid, Input(project_type=data['project_type'], brief=data['brief'], answers=data['answers']), db)

SKU_TEMPLATE = 'sku-offline-inventory-v1'


def sku_draft():
    return {'template_id': SKU_TEMPLATE, 'project_type': 'general',
            'brief': '离线 SKU 库存筛选：根据人工提供的颜色、尺寸和库存观察，生成 Excel 报表。',
            'answers': {
                'goal': '批量判断颜色的所有尺寸是否有货；只有全部明确有货的颜色才可入选。',
                'users': '运营人员提供模拟或授权数据，人工复核结果；不具有店铺写权限。',
                'scope': '支持淘宝、天猫、1688的离线观察数据；JSON 输入、颜色筛选及库存明细 Excel 输出。暂不抓取网页、不自动创建商品。',
                'data': '每个商品含平台、商品ID、颜色、尺寸及三态观察；缺失或矛盾观察标为未知；不含客户或店铺凭据。',
                'security': '本地处理；供应商文本不得成为 Excel 公式；不覆盖已有输出，不外发数据。',
                'failure': '无效输入拒绝；未知或缺货不入选；保留原始输入，人工排查，不自动重试。',
                'deployment': '独立 Python 命令行程序，依赖 openpyxl；不依赖 UDF 进程或数据库；Windows 实机另验。',
                'acceptance': '独立运行验证：全有货入选、部分缺货不入选、缺失及冲突观察不入选、公式样式文本保持字符串、无效输入拒绝、已有输出保持不变。'
            }}


@router.get('/sku-offline-inventory-v1')
def preview_sku(pid: int, db: Session = Depends(get_db)):
    if not db.get(Project, pid):
        raise HTTPException(404, 'Project missing')
    from .import_issues import require_development
    require_development(db, pid)
    data = sku_draft()
    return {'template': data, 'fingerprint': fingerprint({'project_id': pid, 'template': data}), 'requires_review': True}


@router.post('/sku-offline-inventory-v1')
def instantiate_sku(pid: int, p: Instantiate, db: Session = Depends(get_db)):
    view = preview_sku(pid, db)
    if p.fingerprint != view['fingerprint']:
        raise HTTPException(409, 'Template fingerprint mismatch')
    data = view['template']
    return create(pid, Input(project_type=data['project_type'], brief=data['brief'], answers=data['answers']), db)
