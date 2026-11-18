import os
import json
from bs4 import BeautifulSoup

base_dir = "data/synthetic"

def process_corpus():
    for family_folder in os.listdir(base_dir):
        family_path = os.path.join(base_dir, family_folder)
        
        # Ignorer les fichiers et le dossier de dev
        if not os.path.isdir(family_path) or family_folder == "demo_dev":
            continue

        json_path = os.path.join(base_dir, f"dataset_{family_folder}.json")
        
        # Vérifier si le JSON existe et n'est pas vide (ex: alpes_token)
        if not os.path.exists(json_path) or os.path.getsize(json_path) == 0:
            print(f"⚠️ Ignoré : {family_folder} (Manifeste JSON introuvable ou vide)")
            continue

        with open(json_path, "r", encoding="utf-8") as f:
            try:
                manifest = json.load(f)
            except json.JSONDecodeError:
                print(f"❌ Erreur de lecture JSON pour {family_folder}")
                continue

        for doc in manifest.get("documents", []):
            html_path = doc.get("fixture_path")
            pub_date = doc.get("declared_publication_date")
            role = doc.get("intended_evidence_role")

            if not html_path or not os.path.exists(html_path):
                print(f"⚠️ Fichier introuvable : {html_path}")
                continue

            with open(html_path, "r", encoding="utf-8") as f:
                soup = BeautifulSoup(f, "html.parser")

            # 1. Injecter ou mettre à jour la balise meta publication_date
            meta_tag = soup.find("meta", attrs={"name": "publication_date"})
            if meta_tag:
                meta_tag["content"] = pub_date
            else:
                new_meta = soup.new_tag("meta", attrs={"name": "publication_date", "content": pub_date})
                if soup.head:
                    soup.head.append(new_meta)

            # 2. Supprimer les liens RSS partout SAUF sur le document seed
            if role != "seed":
                for rss_link in soup.find_all("link", attrs={"type": "application/rss+xml"}):
                    rss_link.decompose()

            # 3. Purger le bruit HTML hors du <main> qui perturbe l'extracteur
            for noise in soup.find_all(["nav", "aside"]):
                noise.decompose()
            for sidebar in soup.find_all("div", class_="sidebar-panel"):
                sidebar.decompose()

            # Sauvegarder le fichier propre
            with open(html_path, "w", encoding="utf-8") as f:
                # formatter en gardant la structure HTML5
                f.write(str(soup))
            
            print(f"✅ Mis à jour : {html_path} ({pub_date})")

if __name__ == "__main__":
    print("🚀 Lancement du nettoyage du corpus...")
    process_corpus()
    print("🏁 Terminé !")
