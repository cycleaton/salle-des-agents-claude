"""Tests de la Salle des agents : python -m unittest discover -s tests (bibliothèque standard seulement)."""
import importlib.util
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
os.environ["SALLE_CONFIG"] = str(RACINE / "tests" / "aucune-config.json")     # réglages par défaut
spec = importlib.util.spec_from_file_location("serveur", RACINE / "serveur.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)


def ligne(**d):
    return json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n"     # compact, comme Claude Code


def assistant(ts, contenu, stop=None):
    return ligne(type="assistant", timestamp=ts, message={"content": contenu, "stop_reason": stop})


class FausseRequete:
    def __init__(self, ip="127.0.0.1", hote="127.0.0.1:8765", origine=None, entete=False):
        self.client_address = (ip, 50000)
        self.headers = {"Host": hote}
        if origine:
            self.headers["Origin"] = origine
        if entete:
            self.headers["X-Salle-Chat"] = "1"


class TestOutils(unittest.TestCase):
    def test_masquer_les_secrets(self):
        texte = S.masquer("clé sk-ant-api03-abcdefghijklmnopqrstuvwxyz et password=SuperSecret123")
        self.assertNotIn("abcdefghijklmnop", texte)
        self.assertNotIn("SuperSecret123", texte)
        self.assertEqual(S.masquer("Lit C:/projet/.env"), "Lit [fichier protégé]")

    def test_nom_dossier_projet(self):
        self.assertEqual(S.nom_dossier_projet("C:\\Users\\Ana Martin"), "C--Users-Ana-Martin")
        self.assertEqual(S.nom_dossier_projet("/home/ana/mon.projet"), "-home-ana-mon-projet")

    def test_role(self):
        self.assertEqual(S.role_depuis("Tu es le relecteur de code de l'équipe.", None), "Relecteur de code")
        self.assertEqual(S.role_depuis("You are the test engineer for this repo.", None), "Test engineer")
        self.assertEqual(S.role_depuis("Fais ceci.", "Explore"), "Explorateur de code")
        self.assertEqual(S.role_depuis("Fais ceci.", "general-purpose", "Relecture : lot 2"), "Relecteur de code")
        self.assertEqual(S.role_depuis("", None, "Truc"), "Agent polyvalent")
        self.assertEqual(S.role_depuis("Tu es le chef de projet. Fais ça.", None), "Chef de projet")
        self.assertEqual(S.role_depuis("Tu es le développeur interface du projet X.", None), "Développeur interface")

    def test_decrire(self):
        self.assertEqual(S.decrire("Edit", {"file_path": "C:/p/app.py"}), "Modifie app.py")
        self.assertEqual(S.decrire("Bash", {"command": "cd x && npm test"}), "Lance une commande (npm)")

    def test_fusion_config(self):
        c = S.fusionner(S.CONFIG_DEFAUT, {"port": 9000, "chat": {"modele": "opus", "_aide": "x"}})
        self.assertEqual(c["port"], 9000)
        self.assertEqual(c["chat"]["modele"], "opus")
        self.assertEqual(c["chat"]["mode_autorisations"], "acceptEdits")
        self.assertNotIn("_aide", c["chat"])


class TestJournaux(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        self.ancien = dict(S.CONFIG["claude"])
        S.CONFIG["claude"]["dossier"] = str(self.dossier)
        S.CONFIG["claude"]["projets"] = []
        S.CACHE.clear()

    def tearDown(self):
        S.CONFIG["claude"].update(self.ancien)
        S.CACHE.clear()
        shutil.rmtree(self.dossier, ignore_errors=True)

    def ecrire_session(self, projet="C--proj", session="s1"):
        racine = self.dossier / "projects" / projet
        (racine / session / "subagents").mkdir(parents=True)
        (racine / f"{session}.jsonl").write_text(
            ligne(type="user", timestamp="2026-01-01T10:00:00Z", message={"content": "Bonjour"}), encoding="utf8")
        agent = racine / session / "subagents" / "agent-abc123.jsonl"
        agent.write_text(
            ligne(type="user", timestamp="2026-01-01T10:00:00Z", message={"content": "Tu es le testeur de l'équipe. Teste."})
            + assistant("2026-01-01T10:00:05Z", [{"type": "tool_use", "id": "t1", "name": "Write",
                                                   "input": {"file_path": "C:/p/test_panier.py"}}])
            + ligne(type="user", timestamp="2026-01-01T10:00:06Z",
                    message={"content": [{"type": "tool_result", "tool_use_id": "t1"}]})
            + assistant("2026-01-01T10:00:09Z", [{"type": "text", "text": "Tests écrits."}], stop="end_turn"),
            encoding="utf8")
        (racine / session / "subagents" / "agent-abc123.meta.json").write_text(
            json.dumps({"agentType": "general-purpose", "description": "Tests : panier"}), encoding="utf8")
        return agent

    def test_lecture_d_un_agent(self):
        agent = self.ecrire_session()
        j = S.Journal("abc123", agent)
        j.mettre_a_jour()
        self.assertTrue(j.fini)
        self.assertEqual(j.outils, 1)
        self.assertEqual(j.fichiers, ["test_panier.py"])
        self.assertEqual(j.pensee, "Tests écrits.")
        self.assertFalse(j.en_attente)

    def test_decouverte_et_etat(self):
        self.ecrire_session()
        fichiers = S.fichiers_agents()
        self.assertEqual([f[0] for f in fichiers], ["abc123"])
        self.assertTrue(str(S.session_principale()).endswith("s1.jsonl"))
        etat = S._calcul_etat(0)
        self.assertEqual(len(etat["agents"]), 1)
        a = etat["agents"][0]
        self.assertEqual(a["statut"], "terminé")
        self.assertEqual(a["role"], "Testeur")
        self.assertEqual(a["pole"], "qualite")          # règle « test » de organisation.exemple.json
        self.assertEqual(a["sous_chef"], "tests")
        json.dumps(etat, ensure_ascii=False)             # tout doit se convertir en JSON

    def test_filtre_par_projet(self):
        self.ecrire_session(projet="C--autre")
        S.CONFIG["claude"]["projets"] = ["C:/proj"]
        self.assertEqual(S.dossiers_journaux(), [])
        S.CONFIG["claude"]["projets"] = ["C:/autre"]
        self.assertEqual(len(S.dossiers_journaux()), 1)


class TestFichiersDuProjet(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        S.CACHE.clear()

    def tearDown(self):
        shutil.rmtree(self.dossier, ignore_errors=True)

    def test_feuille_de_route(self):
        f = self.dossier / "ROADMAP.md"
        f.write_text("# V1\n- [x] Connexion\n- [ ] **Panier**\n## V2\n* [~] Paiement\n", encoding="utf8")
        r = S.feuille_de_route(f)
        self.assertEqual((r["faites"], r["total"]), (1, 3))
        self.assertEqual([t["etat"] for t in r["taches"]], ["fait", "à faire", "en cours"])
        self.assertEqual(r["taches"][1]["texte"], "Panier")
        self.assertEqual(r["taches"][2]["rubrique"], "V2")

    def test_changelog(self):
        f = self.dossier / "CHANGELOG.md"
        f.write_text("# Journal\n## [Unreleased]\n### Ajouté\n- Panier\n## [1.2.0] - 2026-01-02\n- A\n- B\n"
                     "## [1.1.0] — 2026-01-01 — Première version (déployée)\n- C\n", encoding="utf8")
        ancien = S.CHANGELOG
        S.CHANGELOG = f
        try:
            l = S.livraison()
            self.assertEqual([v["version"] for v in l["versions"]], ["1.2.0", "1.1.0"])
            self.assertEqual(l["versions"][0]["elements"], 2)
            self.assertEqual(l["versions"][0]["date"], "2026-01-02")
            self.assertTrue(l["versions"][1]["deployee"])
            self.assertEqual(S.reunion()["non_publie"], [{"rubrique": "Ajouté", "texte": "Panier"}])
        finally:
            S.CHANGELOG = ancien


class TestChat(unittest.TestCase):
    def test_acces(self):
        self.assertTrue(S.chat_autorise(FausseRequete()))
        self.assertTrue(S.chat_autorise(FausseRequete(hote="localhost:8765", entete=True), ecriture=True))
        self.assertTrue(S.chat_autorise(FausseRequete(ip="::1", hote="[::1]:8765")))
        self.assertFalse(S.chat_autorise(FausseRequete(ip="192.168.1.20", hote="192.168.1.10:8765")))
        self.assertFalse(S.chat_autorise(FausseRequete(hote="site-pirate.com:8765")))
        self.assertFalse(S.chat_autorise(FausseRequete(origine="http://site-pirate.com", entete=True), ecriture=True))
        self.assertFalse(S.chat_autorise(FausseRequete(), ecriture=True))            # sans l'en-tête de la page

    def test_flux_de_claude(self):
        dossier = Path(tempfile.mkdtemp())
        try:
            chat = S.Chat(dossier / "chat.json")
            chat._evenement({"type": "system", "subtype": "init", "session_id": "sess-1"})
            chat._evenement({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": "C:/p/a.py"}}]}})
            self.assertEqual(chat.action, "Lit a.py")
            self.assertTrue(chat._evenement({"type": "assistant", "message": {"content": [{"type": "text", "text": "Fait."}]}}))
            chat._evenement({"type": "assistant", "parent_tool_use_id": "x",
                             "message": {"content": [{"type": "text", "text": "voix d'un sous-agent"}]}})
            self.assertEqual([m["texte"] for m in chat.messages], ["Fait."])
            relu = S.Chat(dossier / "chat.json")
            self.assertEqual(relu.session, "sess-1")
            commande = relu.commande("claude")
            self.assertIn("--resume", commande)
            self.assertEqual(commande[commande.index("--permission-mode") + 1], "acceptEdits")
            relu.nouvelle()
            self.assertEqual((relu.messages, relu.session), ([], None))
        finally:
            shutil.rmtree(dossier, ignore_errors=True)


class TestServeurHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dossier = Path(tempfile.mkdtemp())
        S.CHAT = S.Chat(cls.dossier / "chat.json")
        S.DERNIER_ETAT.clear()
        cls.serveur = S.ThreadingHTTPServer(("127.0.0.1", 0), S.Gestionnaire)
        cls.url = f"http://127.0.0.1:{cls.serveur.server_address[1]}"
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        shutil.rmtree(cls.dossier, ignore_errors=True)

    def lire(self, chemin, donnees=None, entetes=None):
        r = urllib.request.Request(self.url + chemin, data=donnees, headers=entetes or {})
        with urllib.request.urlopen(r, timeout=30) as reponse:
            return reponse.status, reponse.read()

    def test_page_et_etat(self):
        statut, corps = self.lire("/")
        self.assertEqual(statut, 200)
        self.assertIn(b"Parler \xc3\xa0 Claude", corps)
        etat = json.loads(self.lire("/api/etat?heures=1")[1])
        self.assertEqual(etat["titre"], "Salle des agents")
        self.assertIn("organisation", etat)

    def test_chat(self):
        self.assertEqual(json.loads(self.lire("/api/chat")[1])["messages"], [])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.lire("/api/chat", b'{"texte": "x"}', {"Content-Type": "application/json"})
        self.assertEqual(e.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.lire("/api/chat", b'{"texte": "  "}', {"Content-Type": "application/json", "X-Salle-Chat": "1"})
        self.assertEqual(e.exception.code, 409)

    def test_inconnu(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.lire("/../serveur.py")
        self.assertEqual(e.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
