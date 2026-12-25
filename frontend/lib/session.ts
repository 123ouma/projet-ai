// SA-84 : connexion progressive et reprise du dialogue.
// - Visiteur : POST /visitor-sessions crée la session ; le jeton est dans un cookie HttpOnly
//   (SA-25, Fares), que le navigateur renvoie grâce à credentials: "include".
// - Compte : POST /auth/login ou /auth/register (SA-28) donne un jeton Bearer.
// - Liaison : POST /visitor-sessions/{id}/claim rattache la conversation au compte (SA-29).
// - Reprise : on retrouve la session (même navigateur : identifiant gardé ; autre appareil :
//   GET /visitor-sessions/mine) puis son historique (GET /conversations/{id}/messages).

import { API_URL } from "@/lib/assistant";

const CLE_SESSION = "smartcampus.session_id";
const CLE_COMPTE = "smartcampus.compte";

export type Utilisateur = { user_id: number; email: string; full_name: string | null };
export type Compte = { token: string; expires_at: string; user: Utilisateur };
export type MessageMemoire = { role: "user" | "assistant" | "system"; content: string; created_at: string };

export class SessionError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

// ---------- stockage local (navigateur) ----------
function lire(cle: string): string | null {
  try {
    return window.localStorage.getItem(cle);
  } catch {
    return null; // navigation privée stricte : on travaille sans mémoire locale
  }
}

function ecrire(cle: string, valeur: string | null) {
  try {
    if (valeur === null) window.localStorage.removeItem(cle);
    else window.localStorage.setItem(cle, valeur);
  } catch {
    // ignoré : la conversation marche, seule la reprise après rechargement est perdue
  }
}

export const sessionLocale = {
  lire: () => lire(CLE_SESSION),
  ecrire: (id: string | null) => ecrire(CLE_SESSION, id),
};

export const compteLocal = {
  lire(): Compte | null {
    const brut = lire(CLE_COMPTE);
    if (!brut) return null;
    try {
      const compte = JSON.parse(brut) as Compte;
      return new Date(compte.expires_at).getTime() > Date.now() ? compte : null;
    } catch {
      return null;
    }
  },
  ecrire: (compte: Compte | null) => ecrire(CLE_COMPTE, compte ? JSON.stringify(compte) : null),
};

// ---------- appels HTTP ----------
export function entetes(compte: Compte | null, json = false): HeadersInit {
  return {
    ...(json ? { "Content-Type": "application/json" } : {}),
    ...(compte ? { Authorization: `Bearer ${compte.token}` } : {}),
  };
}

async function appel<T>(chemin: string, init: RequestInit = {}): Promise<T> {
  let reponse: Response;
  try {
    reponse = await fetch(`${API_URL}${chemin}`, { credentials: "include", ...init });
  } catch {
    throw new SessionError("Le serveur SmartCampus est injoignable. Vérifiez que le backend est lancé.", 0);
  }
  if (!reponse.ok) {
    let detail = `Erreur ${reponse.status}`;
    try {
      const corps = await reponse.json();
      if (typeof corps?.detail === "string") detail = corps.detail;
      else if (Array.isArray(corps?.detail)) detail = "Vérifiez les champs du formulaire.";
    } catch {
      // corps non JSON
    }
    throw new SessionError(detail, reponse.status);
  }
  return (reponse.status === 204 ? undefined : await reponse.json()) as T;
}

export async function creerSessionVisiteur(): Promise<string> {
  const session = await appel<{ session_id: string }>("/visitor-sessions", { method: "POST" });
  return session.session_id;
}

/** true si la session existe encore et que ce navigateur (cookie) ou ce compte y a accès. */
export async function sessionAccessible(id: string, compte: Compte | null): Promise<boolean> {
  try {
    await appel(`/visitor-sessions/${id}`, { headers: entetes(compte) });
    return true;
  } catch (erreur) {
    if (erreur instanceof SessionError && erreur.status !== 0) return false; // 401/403/404/410
    throw erreur;
  }
}

export async function historique(id: string, compte: Compte | null): Promise<MessageMemoire[]> {
  const corps = await appel<{ messages: MessageMemoire[] }>(`/conversations/${id}/messages`, {
    headers: entetes(compte),
  });
  return corps.messages;
}

export async function mesSessions(compte: Compte): Promise<{ session_id: string }[]> {
  return appel(`/visitor-sessions/mine`, { headers: entetes(compte) });
}

export async function lierSession(id: string, compte: Compte): Promise<void> {
  await appel(`/visitor-sessions/${id}/claim`, { method: "POST", headers: entetes(compte) });
}

export async function terminerSession(id: string, compte: Compte | null): Promise<void> {
  try {
    await appel(`/visitor-sessions/${id}`, { method: "DELETE", headers: entetes(compte) });
  } catch {
    // session déjà expirée ou backend arrêté : on repart de zéro de toute façon
  }
}

type ReponseAuth = { access_token: string; expires_at: string; user: Utilisateur };

function versCompte(r: ReponseAuth): Compte {
  return { token: r.access_token, expires_at: r.expires_at, user: r.user };
}

export async function connexion(email: string, password: string): Promise<Compte> {
  return versCompte(
    await appel<ReponseAuth>("/auth/login", {
      method: "POST",
      headers: entetes(null, true),
      body: JSON.stringify({ email, password }),
    }),
  );
}

export async function inscription(email: string, password: string, full_name: string): Promise<Compte> {
  return versCompte(
    await appel<ReponseAuth>("/auth/register", {
      method: "POST",
      headers: entetes(null, true),
      body: JSON.stringify({ email, password, full_name: full_name || null }),
    }),
  );
}

export async function deconnexion(compte: Compte): Promise<void> {
  try {
    await appel("/auth/logout", { method: "POST", headers: entetes(compte) });
  } catch {
    // jeton déjà expiré : la déconnexion locale suffit
  }
}
