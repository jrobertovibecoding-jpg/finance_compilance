import { expect, test } from "@playwright/test";

test("fluxo critico JR FinCloud v2: registro, login, navegacao nos modulos e zero erros de console", async ({
  page,
  request,
}) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(err.message));

  const email = `e2e_${Date.now()}@jrfincloud.com.br`;
  const senha = "SenhaE2E@2026";

  // Cria tenant de teste via API v2
  const reg = await request.post("/api/v2/auth/register-tenant", {
    data: {
      nome_empresa: "LALUA E2E TESTE LTDA",
      cnpj: "10436619000105",
      is_bpo_partner: false,
      admin_nome: "Roberto E2E",
      admin_email: email,
      admin_senha: senha,
    },
  });
  expect(reg.status()).toBe(201);

  // Abre raiz "/" (frontend-v2 promovido) e faz login
  await page.goto("/");
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', senha);
  await page.click('button[type="submit"]');

  // Verifica Contas a Pagar carregado
  await expect(page.getByRole("heading", { name: "Contas a Pagar" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Autorização de Pagamentos/i })).toBeVisible();

  // Abre Autorização de Pagamentos e alterna para aba Transferências
  await page.getByRole("button", { name: /Autorização de Pagamentos/i }).click();
  await expect(page.getByText("Autorização de Pagamentos & Transferências")).toBeVisible();
  await page.getByRole("button", { name: /Transferências/i }).click();
  await expect(page.getByText(/Integração automática/i)).toBeVisible();
  await page.getByRole("button", { name: "Fechar" }).click();

  // Navega pelos módulos lazy-loaded críticos
  for (const label of [
    "Fluxo de Caixa Diário",
    "Orçamento por Gestor",
    "DRE Gerencial (CFO)",
    "Remessa CNAB 240",
    "GNRE / DUA-ES / SP",
    "Cadastros & Auditoria",
  ]) {
    await page.getByRole("button", { name: label }).click();
    await page.waitForTimeout(250);
  }

  expect(pageErrors).toEqual([]);
});
