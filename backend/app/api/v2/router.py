from fastapi import APIRouter

from . import auth_workspaces, billing, cadastros, compras, erp_compat, faccao, gnre, integracoes, jobs, marketing, operacional, orcamento, receber, relatorios, retencoes, sefaz, storage, superadmin, titulos, vnda

router = APIRouter(tags=["JR FinCloud v2 (SaaS Multi-Tenant)"])

router.include_router(auth_workspaces.router)
router.include_router(superadmin.router)
router.include_router(billing.router)
router.include_router(cadastros.router)
router.include_router(compras.router)
router.include_router(titulos.router)
router.include_router(operacional.router)
router.include_router(relatorios.router)
router.include_router(orcamento.router)
router.include_router(retencoes.router)
router.include_router(receber.router)
router.include_router(sefaz.router)
router.include_router(marketing.router)
router.include_router(gnre.router)
router.include_router(integracoes.router)
router.include_router(jobs.router)
router.include_router(faccao.router)
router.include_router(vnda.router)
router.include_router(storage.router)
router.include_router(erp_compat.router, prefix="/erp")
