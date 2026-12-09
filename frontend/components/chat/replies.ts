// Réponses courtes de l'assistant, dans la langue du candidat (fr, en, arabizi).
// Règles fixes à partir de l'intention et du profil cumulé : aucune information sur les
// formations n'est inventée. Les vraies réponses rédigées arriveront avec le RAG (SA-54/SA-55).

import type { Intent, Language, Profil } from "@/lib/assistant";

type Textes = {
  intro: Partial<Record<Intent, string>>;
  autres: Record<"confirm" | "reschedule" | "cancel" | "unclear", string>;
  budgetNote: (budget: string) => string;
  enLigne: string;
  surPlace: string;
  demanderBudget: string;
  demanderMode: string;
  profilComplet: string;
  dejaNote: string;
};

const TEXTES: Record<Language, Textes> = {
  fr: {
    intro: {
      orientation: "Je vous aide à trouver une formation adaptée.",
      information: "Je note votre question.",
      registration: "Je peux vous accompagner pour la préinscription.",
    },
    autres: {
      confirm: "C'est noté, merci pour votre confirmation.",
      reschedule: "D'accord, je transmets votre demande de report de rendez-vous.",
      cancel: "D'accord, je prends en compte votre demande d'annulation.",
      unclear: "Je n'ai pas bien compris. Pouvez-vous reformuler ?",
    },
    budgetNote: (b) => `C'est noté : budget de ${b} DT par an.`,
    enLigne: "C'est noté : formation en ligne.",
    surPlace: "C'est noté : formation sur place.",
    demanderBudget: "Quel est votre budget annuel, en dinars ?",
    demanderMode: "Préférez-vous une formation en ligne ou sur place ?",
    profilComplet: "Merci, j'ai les informations principales de votre profil.",
    dejaNote: "C'est bien noté.",
  },
  en: {
    intro: {
      orientation: "I'll help you find a suitable program.",
      information: "Noted, thanks for your question.",
      registration: "I can guide you through pre-registration.",
    },
    autres: {
      confirm: "Noted, thank you for confirming.",
      reschedule: "Okay, I'll forward your request to reschedule the appointment.",
      cancel: "Okay, I've noted your cancellation request.",
      unclear: "I didn't quite understand. Could you rephrase?",
    },
    budgetNote: (b) => `Noted: a budget of ${b} TND per year.`,
    enLigne: "Noted: an online program.",
    surPlace: "Noted: an on-site program.",
    demanderBudget: "What is your yearly budget, in dinars?",
    demanderMode: "Do you prefer an online or an on-site program?",
    profilComplet: "Thanks, I have the main details of your profile.",
    dejaNote: "Got it.",
  },
  arabizi: {
    intro: {
      orientation: "Nejem n3awnek bech tal9a formation tnasbek.",
      information: "Fhemt so2alek.",
      registration: "Nejem n3awnek fel préinscription.",
    },
    autres: {
      confirm: "Mrigel, merci 3al confirmation.",
      reschedule: "Behi, bech nab3th talab ta2khir el rendez-vous.",
      cancel: "Behi, sajjelt talab el annulation.",
      unclear: "Ma fhemtekch mlih. Tnajem t3awed b tari9a okhra?",
    },
    budgetNote: (b) => `Mrigel: el budget mte3ek ${b} DT fel 3am.`,
    enLigne: "Mrigel: formation online.",
    surPlace: "Mrigel: formation présentiel.",
    demanderBudget: "9addech el budget mte3ek fel 3am, bel dinar?",
    demanderMode: "T7eb formation online wala présentiel?",
    profilComplet: "Merci, 3andi l'essentiel 3al profil mte3ek.",
    dejaNote: "Mrigel.",
  },
};

const PROFIL_UTILE = new Set<Intent>(["orientation", "information", "registration"]);

function complet(p: Profil | null): boolean {
  return p !== null && p.budget_dt !== null && p.online !== null;
}

/**
 * Construit une réponse courte sans répéter l'introduction à chaque tour :
 * - l'introduction d'une demande n'est dite qu'une fois par conversation ;
 * - une nouvelle information (budget, mode) est confirmée ;
 * - on demande seulement ce qui manque encore, ou on signale une fois que le profil est complet.
 */
export function construireReponse(
  intent: Intent,
  profil: Profil,
  precedent: Profil | null,
  langue: Language,
  dejaIntroduits: ReadonlySet<Intent> = new Set(),
): string[] {
  const t = TEXTES[langue];
  if (intent === "confirm" || intent === "reschedule" || intent === "cancel" || intent === "unclear") {
    return [t.autres[intent]];
  }

  const lignes: string[] = [];
  // L'introduction d'une demande n'est dite qu'une fois par conversation,
  // même si un message « pas clair » ou un rendez-vous s'intercale.
  if (!dejaIntroduits.has(intent) && t.intro[intent]) lignes.push(t.intro[intent]);

  // Au premier message, pas d'accusé de réception : l'introduction et la question suffisent.
  if (precedent !== null && profil.budget_dt !== null && profil.budget_dt !== precedent.budget_dt) {
    lignes.push(t.budgetNote(profil.budget_dt.toLocaleString("fr-FR")));
  }
  if (precedent !== null && profil.online !== null && profil.online !== precedent.online) {
    lignes.push(profil.online ? t.enLigne : t.surPlace);
  }

  if (PROFIL_UTILE.has(intent)) {
    if (profil.budget_dt === null) lignes.push(t.demanderBudget);
    else if (profil.online === null) lignes.push(t.demanderMode);
    else if (!complet(precedent)) lignes.push(t.profilComplet);
  }

  return lignes.length > 0 ? lignes : [t.dejaNote];
}
