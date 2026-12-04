/** Parcours de démonstration (README §31) dans un vrai navigateur, avec le simulateur. */
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const shots = process.env.E2E_SHOTS;
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

let consoleErrors: string[] = [];

test.beforeEach(({ page }) => {
  consoleErrors = [];
  page.on("pageerror", (error) => consoleErrors.push(String(error)));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(`${message.text()} ${message.location().url}`);
  });
});

test.afterEach(() => {
  expect(consoleErrors).toEqual([]);
});

async function register(page: Page) {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await page.getByRole("button", { name: "Pas encore de compte ? Créer un compte" }).click();
  await page.getByLabel("Nom affiché").fill("Test E2E");
  await page.getByLabel("Adresse e-mail").fill(`e2e-${Date.now()}-${Math.random().toString(36).slice(2)}@example.org`);
  await page.getByLabel("Mot de passe", { exact: true }).fill("mot-de-passe-e2e-123");
  await page.getByRole("button", { name: "Créer un compte", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Que voulez-vous améliorer aujourd'hui ?" })).toBeVisible();
}

async function openExample(page: Page) {
  await page.getByRole("button", { name: "Ouvrir", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Contenu du document" })).toBeVisible();
}

async function accessibility(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(
    result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 4).join(" | ")}`),
  ).toEqual([]);
}

test("parcours complet : analyser, décider, synthétiser, restructurer, exporter", async ({ page }) => {
  await page.goto("/login");
  await accessibility(page);
  await shot(page, "00-connexion");
  await register(page);
  await shot(page, "01-accueil");
  await accessibility(page);
  await openExample(page);
  const editor = page.getByRole("textbox", { name: "Contenu du document" });
  const cards = page.getByTestId("suggestion-card");

  await page.getByRole("button", { name: "Analyser", exact: true }).first().click();
  await expect(page.getByTestId("health-score")).toHaveText(/^\d+$/, { timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Contradiction Budget global incohérent" })).toBeVisible();
  await shot(page, "02-analyse");
  await page.getByRole("tab", { name: "Suggestions" }).click();
  await expect(cards.first()).toBeVisible({ timeout: 30_000 });
  await expect(page.locator(".sg-corrections").first()).toBeVisible();
  await expect(cards.filter({ hasText: "Budget global incohérent" })).toBeVisible();
  const total = await cards.count();
  await shot(page, "02-suggestions");
  await accessibility(page);

  // Accepter une correction : le texte de l'éditeur change.
  const grammar = cards.filter({ hasText: "déterminant pluriel" });
  await grammar.getByRole("button", { name: "Accepter" }).click();
  await expect(editor).toContainText("Les participants ont rappelé");
  await expect(cards).toHaveCount(total - 1);

  // Annuler dans l'éditeur, puis rétablir.
  await editor.click();
  await page.keyboard.press("Control+z");
  await expect(editor).toContainText("Les participant ont rappelé");
  await page.keyboard.press("Control+Shift+z");
  await expect(editor).toContainText("Les participants ont rappelé");
  await expect(page.getByTestId("save-state")).toHaveText("Enregistré", { timeout: 10_000 });

  // Arbitrer une contradiction : aucune option présélectionnée.
  const contradiction = cards.filter({ hasText: "Budget global incohérent" });
  await expect(contradiction.getByRole("button", { name: "Appliquer" })).toBeDisabled();
  await contradiction.getByLabel("Retenir 15 000 €").check();
  await contradiction.getByRole("button", { name: "Appliquer" }).click();
  await expect(contradiction).toHaveCount(0);
  await expect(editor).not.toContainText("12 000 €");

  // Répondre à une question : insertion littérale.
  const question = cards.filter({ hasText: "À quelle date la réunion a-t-elle eu lieu ?" });
  await question.getByRole("textbox").fill("12 janvier 2026");
  await question.getByRole("button", { name: "Insérer" }).click();
  await expect(editor).toContainText("Date de la réunion : 12 janvier 2026");

  // Lot sur les corrections.
  await page.getByRole("button", { name: /^Corrections \d+$/ }).click();
  await page.getByRole("button", { name: /^Tout accepter : Corrections/ }).click();
  const batch = page.getByRole("dialog", { name: "Confirmer l’application en lot" });
  await expect(batch).toBeVisible();
  await expect(page.locator(".tiptap")).toContainText("mettre a jour certains");
  await batch.getByRole("button", { name: "Appliquer", exact: true }).click();
  await expect(editor).toContainText("Étaient présents");
  await expect(editor).toContainText("mettre à jour certains");
  await page.getByLabel("État des suggestions").selectOption("accepted");
  await expect(page.getByText(/préposition « à »/, { exact: false })).toBeVisible();

  await page.getByRole("tab", { name: "Analyse" }).click();
  await expect(page.getByTestId("health-score")).toHaveText(/^\d+$/);
  await page.getByRole("button", { name: "Vérifier avant publication" }).click();
  await expect(page.getByText(/contradiction\(s\) non résolue/)).toBeVisible();
  await shot(page, "03-sante");
  await accessibility(page);

  await page.getByRole("tab", { name: "Synthèse" }).click();
  await page.getByRole("button", { name: "Générer la synthèse" }).click();
  await expect(page.getByRole("heading", { name: "Résumé" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Questions ouvertes" })).toBeVisible();
  await accessibility(page);

  await page.getByRole("button", { name: "Extraire les données" }).click();
  await expect(page.getByText("actions[0].owner", { exact: true })).toBeVisible();
  const extraction = page.waitForEvent("download");
  await page.getByRole("button", { name: "Télécharger l’extraction JSON" }).click();
  expect((await extraction).suggestedFilename()).toBe("extraction.json");
  await accessibility(page);

  await page.getByRole("button", { name: "Demandez à DocAgent…" }).click();
  await expect(page.getByLabel("Votre question sur le document")).toBeFocused();
  await page.getByLabel("Votre question sur le document").fill("Quelles actions n'ont pas d'échéance ?");
  await page.getByRole("button", { name: "Envoyer" }).click();
  await expect(page.getByText("(Simulation) Voici les actions du document")).toBeVisible();
  await page.getByLabel("Votre question sur le document").fill("je veux un resumer plus detaille");
  await page.getByRole("button", { name: "Envoyer" }).click();
  await expect(page.getByRole("log").getByRole("heading", { name: "Résumé" })).toBeVisible({ timeout: 30_000 });
  await shot(page, "04-assistant");
  await accessibility(page);

  await page.getByRole("button", { name: "Exporter", exact: true }).click();
  await page.getByLabel("Markdown (.md)").check();
  await shot(page, "06-export");
  await accessibility(page);
  const download = page.waitForEvent("download");
  await page.getByRole("dialog").getByRole("button", { name: "Exporter" }).click();
  expect((await download).suggestedFilename()).toBe("cr-reunion-portail.md");

  await page.getByRole("tab", { name: "Synthèse" }).click();
  const workspaceUrl = page.url();
  await page.getByRole("button", { name: "Préparer une proposition" }).click();
  await expect(page.getByRole("heading", { name: "Proposition de restructuration" })).toBeVisible({ timeout: 30_000 });
  await expect(page).toHaveURL(workspaceUrl);
  await expect(page.getByText(/Couverture : \d+ \/ \d+ blocs repris/)).toBeVisible();
  await shot(page, "05-proposition");
  await accessibility(page);
  await page.getByRole("button", { name: "Appliquer la proposition" }).click();
  await expect(editor).toContainText("Points abordés");

  await page.getByRole("button", { name: "Versions", exact: true }).click();
  await expect(page.getByRole("dialog").getByText("Avant restructuration")).toBeVisible();
  await shot(page, "07-versions");
  await accessibility(page);
  await page.keyboard.press("Escape");
});

test("saisie, sauvegarde automatique, rechargement et actions sur la sélection", async ({ page }) => {
  await register(page);
  await page.getByLabel("Coller un texte").last().fill("Première ligne du document de test.");
  await page.getByRole("button", { name: "Créer le document" }).click();
  const editor = page.getByRole("textbox", { name: "Contenu du document" });
  await expect(editor).toContainText("Première ligne");

  await editor.getByText("Première ligne du document de test.").click();
  await page.getByRole("button", { name: "Titre 2", exact: true }).click();
  await expect(editor.getByRole("heading", { level: 2 })).toHaveText("Première ligne du document de test.");
  await page.getByRole("button", { name: "Annuler la frappe" }).click();
  await expect(editor.getByRole("heading", { level: 2 })).toHaveCount(0);
  await page.keyboard.press("End");
  await page.keyboard.press("Enter");
  await page.keyboard.type("Les participant ont rappelé la date.");
  await expect(page.getByTestId("save-state")).toHaveText("Enregistré", { timeout: 10_000 });
  await page.reload();
  await expect(editor).toContainText("Les participant ont rappelé la date.");

  await editor.getByText("Les participant ont rappelé la date.").selectText();
  await page.getByRole("toolbar", { name: "Actions sur la sélection" }).getByRole("button", { name: "Corriger" }).click();
  const card = page.getByTestId("suggestion-card").filter({ hasText: "participants" });
  await expect(card).toBeVisible();
  await expect(card.getByText("Texte original", { exact: true })).toBeVisible();
  await expect(card.getByText("Texte proposé", { exact: true })).toBeVisible();
  await expect(editor).toContainText("Les participant ont rappelé la date.");
  await expect(page.getByLabel("Contexte", { exact: true })).toHaveValue("selection");
  await shot(page, "03-correction-contextuelle");

  // Raccourci clavier sur la carte focalisée.
  await card.focus();
  await page.keyboard.press("a");
  await expect(editor).toContainText("Les participants ont rappelé la date.");
  await expect(page.getByText("Modification appliquée.", { exact: true })).toBeVisible();

  await editor.getByText("Les participants ont rappelé la date.").selectText();
  await page.getByRole("button", { name: "Autres actions sur la sélection" }).click();
  await page.getByRole("menuitem", { name: "Résumer", exact: true }).click();
  const composer = page.getByLabel("Votre question sur le document");
  await expect(composer).toBeFocused();
  await expect(composer).toHaveValue(/passage sélectionné/);
  await page.getByRole("button", { name: "Envoyer" }).click();
  await expect(page.getByRole("log").getByText("Les participants ont rappelé la date.", { exact: false })).toBeVisible();
});

test("thème sombre et écran mobile", async ({ page }) => {
  await page.setViewportSize({ width: 948, height: 680 });
  await register(page);
  await openExample(page);
  await page.getByRole("button", { name: "Masquer la navigation" }).click();
  await expect(page.getByRole("navigation", { name: "Espace de travail" })).toBeHidden();
  await page.getByRole("button", { name: "Afficher la navigation" }).click();
  const resize = page.getByRole("separator", { name: "Largeur de l’assistant" });
  await resize.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(resize).toHaveAttribute("aria-valuenow", "314");
  await page.getByRole("complementary", { name: "Assistant DocAgent" }).getByRole("button", { name: "Masquer l’assistant" }).click();
  await expect(resize).toBeHidden();
  await page.getByRole("button", { name: "Ouvrir l’assistant" }).click();
  await page.getByRole("button", { name: "Analyser", exact: true }).first().click();
  await expect(page.getByTestId("health-score")).toHaveText(/^\d+$/, { timeout: 30_000 });
  await shot(page, "06-analyse-reference");
  await page.getByRole("tab", { name: "Suggestions" }).click();
  await expect(page.getByTestId("suggestion-card").first()).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Paramètres" }).click();
  const settings = page.getByRole("dialog", { name: "Paramètres" });
  await settings.getByRole("button", { name: "Changer de thème" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await shot(page, "08-parametres");
  await settings.getByRole("button", { name: "Fermer" }).click();
  await shot(page, "06-sombre");
  await accessibility(page);

  await page.setViewportSize({ width: 390, height: 780 });
  await shot(page, "07-mobile");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await page.getByRole("button", { name: /Suggestions$/ }).click();
  await expect(page.getByTestId("suggestion-card").first()).toBeVisible();
  await shot(page, "08-mobile-panneau");
  await accessibility(page);
});
