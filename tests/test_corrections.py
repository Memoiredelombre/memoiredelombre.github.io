"""
Non-régression des corrections issues de l'audit :
 1. liens des Notes : un guillemet dans une URL ne peut plus injecter de code
 2. liens de sources : seules les adresses http(s)/www deviennent cliquables
 3. plus-value du dashboard calculée sur les objets ayant prix ET valeur
 4. barres cliquables (fabricants, régions) : noms avec guillemets/antislash OK,
    et le catalogue affiche exactement le nombre indiqué par la barre

Lancer : python3 tests/test_corrections.py
Prérequis : python3 tests/build_preview.py
"""
import asyncio
import pathlib
from playwright.async_api import async_playwright

PREVIEW = pathlib.Path(__file__).resolve().parent / "preview.html"
FAILURES = []


def check(label, condition, detail=""):
    print(f"[{'OK' if condition else 'FAIL'}] {label}" + (f" — {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(label)


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/opt/pw-browsers/chromium")
        page = await browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"file://{PREVIEW}")
        await page.wait_for_timeout(1000)
        await page.fill("#loginEmail", "admin@test.fr")
        await page.fill("#loginPassword", "test1234")
        await page.click("#loginSubmitBtn")
        await page.wait_for_timeout(1500)

        # ---- 1. Notes : pas d'injection d'attribut ----
        r = await page.evaluate("""() => {
            const d = document.createElement('div');
            d.innerHTML = formatRichText('Voir http://a.com/x"onmouseover="window.__pwn=1" fin');
            const a = d.querySelector('a');
            return { attrs: [...a.attributes].map(x => x.name), nb: d.querySelectorAll('a').length };
        }""")
        check("notes : aucun attribut injecté par un guillemet dans l'URL", "onmouseover" not in r["attrs"], str(r))
        r = await page.evaluate("() => formatRichText('lien http://a.com/**x** ok **gras** et *ital*')")
        check("notes : les * dans une URL ne cassent pas le lien", 'href="http://a.com/**x**"' in r, r)
        check("notes : gras et italique toujours pris en charge", "<strong>gras</strong>" in r and "<em>ital</em>" in r, r)
        check("notes : lien www. complété en https", 'href="https://www.exemple.fr"' in await page.evaluate("() => formatRichText('www.exemple.fr')"))
        await page.evaluate("() => { ALL_OBJETS[5].notes = 'x http://a.com/x\"onmouseover=\"window.__pwn=1\" y'; showFiche(ALL_OBJETS[5].uid); }")
        await page.wait_for_timeout(600)
        await page.locator(".rich-text a").first.hover()
        await page.wait_for_timeout(200)
        check("notes : le survol d'un lien piégé n'exécute rien", await page.evaluate("() => window.__pwn") is None)

        # ---- 2. Sources : javascript: non cliquable ----
        r = await page.evaluate("""() => [safeLinkUrl('javascript:alert(1)'), safeLinkUrl(' https://a.fr/x '), safeLinkUrl('www.a.fr'), safeLinkUrl('data:text/html,x')]""")
        check("sources : javascript: et data: refusés, http(s)/www acceptés",
              r == ["", "https://a.fr/x", "https://www.a.fr", ""], str(r))

        # ---- 3. Plus-value sur objets comparables ----
        r = await page.evaluate("""() => {
            ALL_OBJETS.length = 3;
            Object.assign(ALL_OBJETS[0], {prix_achat: 100, valeur_estimee_actuelle: 150});
            Object.assign(ALL_OBJETS[1], {prix_achat: null, valeur_estimee_actuelle: 200});
            Object.assign(ALL_OBJETS[2], {prix_achat: 50, valeur_estimee_actuelle: null});
            renderDashboard();
            const g = id => document.getElementById(id).textContent;
            return { pv: g('kpiPlusValue'), pct: g('kpiPlusValuePct'), moy: g('kpiPlusValueMoy') };
        }""")
        check("plus-value : 50 € (et non 200 €) sur l'objet comparable", r["pv"].startswith("50,00"), str(r))
        check("plus-value : +50 % sur 1 objet", r["pct"].startswith("+50%") and "1 objet" in r["pct"], str(r))
        check("plus-value : moyenne sur les objets comparables", r["moy"].startswith("50,00"), str(r))
        r = await page.evaluate("""() => {
            ALL_OBJETS.forEach(o => { o.prix_achat = null; o.valeur_estimee_actuelle = null; });
            renderDashboard();
            return document.getElementById('kpiPlusValue').textContent + '|' + document.getElementById('kpiPlusValuePct').textContent;
        }""")
        check("plus-value : sans objet comparable, tirets (pas de 0,00 €)", r == "—|—", r)

        # ---- 4. Barres cliquables ----
        await page.reload()
        await page.wait_for_timeout(1000)
        await page.fill("#loginEmail", "admin@test.fr")
        await page.fill("#loginPassword", "test1234")
        await page.click("#loginSubmitBtn")
        await page.wait_for_timeout(1500)
        await page.evaluate("""() => {
            ALL_OBJETS.forEach(o => { o.fabricant = null; o.region = null; });
            ALL_OBJETS[0].fabricant = 'Maison "Dupont" & Fils';
            ALL_OBJETS[1].fabricant = 'Maison "Dupont" & Fils';
            ALL_OBJETS[2].fabricant = "L'Atelier";
            ALL_OBJETS[3].fabricant = 'Back\\\\slash';
            ALL_OBJETS[4].titre = 'Proche de Maison "Dupont" & Fils';
            ALL_OBJETS[5].notes = "cité : L'Atelier";
            ALL_OBJETS[0].region = 'Bretagne'; ALL_OBJETS[1].region = 'Bretagne; Normandie';
            ALL_OBJETS[6].titre = 'Insigne de Bretagne'; ALL_OBJETS[7].notes = 'trouvé en Bretagne';
            renderFabricantChart(); renderDepartementChart();
            switchView('dashboard');
        }""")
        await page.wait_for_timeout(500)
        rows = page.locator("#fabricantList .prov-row")
        for i in range(await rows.count()):
            txt = (await rows.nth(i).inner_text()).replace("\n", " ")
            n_bar = int(txt.rsplit(" ", 1)[1])
            nom = txt.rsplit(" ", 1)[0]
            before = len(errors)
            await rows.nth(i).click()
            await page.wait_for_timeout(400)
            tuiles = await page.evaluate("() => CATALOGUE_ITEMS.length")
            tag = await page.evaluate("() => document.getElementById('quickFilterTag').textContent")
            check(f"fabricant « {nom} » : le catalogue affiche {n_bar} objet(s) comme la barre", tuiles == n_bar and len(errors) == before, f"{tuiles} vs {n_bar} {errors[before:]}")
            check(f"fabricant « {nom} » : puce de filtre visible", "Fabricant" in tag, tag)
            await page.evaluate("() => switchView('dashboard')")
            await page.wait_for_timeout(300)
        # région exacte
        row = page.locator("#departementList .prov-row", has_text="Bretagne").first
        txt = (await row.inner_text()).replace("\n", " ")
        n_bar = int(txt.rsplit(" ", 1)[1])
        await row.click()
        await page.wait_for_timeout(400)
        tuiles = await page.evaluate("() => CATALOGUE_ITEMS.length")
        check("région Bretagne : le catalogue affiche exactement le nombre de la barre", tuiles == n_bar == 2, f"{tuiles} vs {n_bar}")
        # on retire le filtre avec la croix
        await page.click("#quickFilterTag button")
        await page.wait_for_timeout(300)
        total = await page.evaluate("() => ALL_OBJETS.length")
        check("la croix de la puce retire le filtre", await page.evaluate("() => CATALOGUE_ITEMS.length") == total)
        check("aucune erreur JavaScript", not errors, str(errors))

        # ---- 5. Recherche sur mobile : clavier ----
        mctx = await browser.new_context(viewport={"width": 390, "height": 800}, has_touch=True, is_mobile=True)
        m = await mctx.new_page()
        merrs = []
        m.on("pageerror", lambda e: merrs.append(str(e)))
        await m.goto(f"file://{PREVIEW}")
        await m.wait_for_timeout(1000)
        if await m.locator("#loginCancelBtn").is_visible():
            await m.click("#loginCancelBtn")
        await m.wait_for_timeout(500)
        ST = "() => ({v: document.getElementById('searchInput').value, n: CATALOGUE_ITEMS.length, view: document.querySelector('section.view.active').id, focus: document.activeElement && document.activeElement.id})"
        await m.tap("#searchInput")
        await m.keyboard.type("objet test 1", delay=20)
        await m.wait_for_timeout(300)
        await m.set_viewport_size({"width": 390, "height": 450})  # le clavier s'ouvre
        await m.wait_for_timeout(300)
        st = await m.evaluate(ST)
        check("mobile : la recherche s'applique en tapant", st["n"] == 11 and st["view"] == "view-catalogue", str(st))
        attrs = await m.evaluate("() => document.getElementById('searchInput').getAttribute('enterkeyhint')")
        check("mobile : le clavier propose la touche « Rechercher »", attrs == "search", str(attrs))
        await m.keyboard.press("Enter")
        await m.wait_for_timeout(200)
        st = await m.evaluate(ST)
        check("mobile : la touche Entrée ferme le clavier (champ quitté)", st["focus"] != "searchInput", str(st))
        check("mobile : Entrée garde la recherche et ses résultats", st["v"] == "objet test 1" and st["n"] == 11, str(st))
        # le clavier est ouvert et un « retour » sert à le fermer
        await m.tap("#searchInput")
        await m.wait_for_timeout(200)
        await m.set_viewport_size({"width": 390, "height": 450})
        await m.wait_for_timeout(200)
        await m.go_back()
        await m.wait_for_timeout(500)
        st = await m.evaluate(ST)
        check("mobile : un retour pendant que le clavier est ouvert garde la recherche",
              st["view"] == "view-catalogue" and st["v"] == "objet test 1" and st["n"] == 11, str(st))
        check("mobile : ce retour referme le clavier", st["focus"] != "searchInput", str(st))
        # clavier fermé depuis un moment : le retour fonctionne normalement
        await m.set_viewport_size({"width": 390, "height": 800})
        await m.wait_for_timeout(1500)
        await m.go_back()
        await m.wait_for_timeout(500)
        st = await m.evaluate(ST)
        check("mobile : clavier fermé, le retour ramène bien à l'écran précédent", st["view"] == "view-dashboard", str(st))
        check("mobile : aucune erreur JavaScript", not merrs, str(merrs))
        await mctx.close()

        # ---- 6. Changement de rubrique : arrivée en haut de page ; retour de fiche : même position ----
        dpage = await browser.new_page(viewport={"width": 1440, "height": 900})
        derrs = []
        dpage.on("pageerror", lambda e: derrs.append(str(e)))
        await dpage.goto(f"file://{PREVIEW}")
        await dpage.wait_for_timeout(1000)
        await dpage.fill("#loginEmail", "admin@test.fr")
        await dpage.fill("#loginPassword", "test1234")
        await dpage.click("#loginSubmitBtn")
        await dpage.wait_for_timeout(1500)
        await dpage.evaluate("""() => {
            const base = ALL_OBJETS[0];
            for (let i = 0; i < 90; i++) ALL_OBJETS.push(Object.assign({}, base, {uid: 'sc-' + i, id_public: 'SC-' + i, titre: 'Défilement ' + i}));
            ALL_WISHLIST.length || 0;
        }""")
        for cible in ["galerie", "wishlist", "dashboard"]:
            await dpage.click('nav.tabs button[data-view="catalogue"]')
            await dpage.wait_for_timeout(500)
            await dpage.evaluate("() => { renderGrid('Tous', ''); window.scrollTo(0, 1200); }")
            await dpage.wait_for_timeout(300)
            avant = await dpage.evaluate("() => window.scrollY")
            await dpage.click(f'nav.tabs button[data-view="{cible}"]')
            await dpage.wait_for_timeout(500)
            apres = await dpage.evaluate("() => window.scrollY")
            check(f"menu : du catalogue défilé vers « {cible} », on arrive en haut", avant > 500 and apres == 0, f"avant={avant} après={apres}")
        # retour depuis une fiche : même position dans la liste
        await dpage.click('nav.tabs button[data-view="catalogue"]')
        await dpage.wait_for_timeout(500)
        await dpage.evaluate("() => { renderGrid('Tous', ''); window.scrollTo(0, 1500); }")
        await dpage.wait_for_timeout(300)
        y0 = await dpage.evaluate("() => window.scrollY")
        await dpage.evaluate("() => { CATALOGUE_SCROLL_Y = window.scrollY; }")
        await dpage.locator("#catalogueGrid [data-uid]").nth(20).scroll_into_view_if_needed()
        await dpage.evaluate("() => { CATALOGUE_SCROLL_Y = window.scrollY; }")
        y1 = await dpage.evaluate("() => CATALOGUE_SCROLL_Y")
        await dpage.locator("#catalogueGrid [data-uid]").nth(20).click()
        await dpage.wait_for_timeout(600)
        check("fiche ouverte depuis la liste défilée", await dpage.evaluate("() => document.querySelector('section.view.active').id") == "view-fiche")
        await dpage.click("#backBtn")
        await dpage.wait_for_timeout(700)
        y2 = await dpage.evaluate("() => window.scrollY")
        check("retour de la fiche : on retrouve la même position dans le catalogue", abs(y2 - y1) < 5 and y1 > 500, f"avant={y1} après={y2}")
        check("défilement : aucune erreur JavaScript", not derrs, str(derrs))
        await dpage.close()

        # ---- 7. Galerie : ordre alphabétique ; photo agrandie sans texte d'aide ----
        gpage = await browser.new_page(viewport={"width": 1440, "height": 900})
        gerrs = []
        gpage.on("pageerror", lambda e: gerrs.append(str(e)))
        await gpage.goto(f"file://{PREVIEW}")
        await gpage.wait_for_timeout(1000)
        if await gpage.locator("#loginCancelBtn").is_visible():
            await gpage.click("#loginCancelBtn")
        await gpage.wait_for_timeout(500)
        await gpage.evaluate("""() => {
            const titres = ['Zèbre', 'émail Croix', 'Brassard FFI 10', 'Brassard FFI 2', 'Alpha', 'Écusson', 'insigne a', 'Insigne B'];
            ALL_OBJETS.forEach((o, i) => { o.titre = i < titres.length ? titres[i] : 'Objet ' + String(i).padStart(2, '0'); });
        }""")
        await gpage.click('nav.tabs button[data-view="galerie"]')
        await gpage.wait_for_timeout(600)
        caps = await gpage.evaluate("() => [...document.querySelectorAll('#igGallery .ig-tile-caption')].map(e => e.textContent)")
        attendu = ['Alpha', 'Brassard FFI 2', 'Brassard FFI 10', 'Écusson', 'émail Croix', 'insigne a', 'Insigne B']
        check("galerie : ordre alphabétique (sans tenir compte des accents ni de la casse, nombres dans l'ordre)",
              caps[:7] == attendu and caps[-1] == 'Zèbre', str(caps[:9]))
        check("galerie : toutes les photos sont présentes", len(caps) == 30, str(len(caps)))
        # un objet ajouté se place à sa place alphabétique
        await gpage.evaluate("""() => {
            ALL_OBJETS.push(Object.assign({}, ALL_OBJETS[0], {uid: 'nouveau-1', id_public: 'ZZZ-1', titre: 'Aaa nouvel objet'}));
            PHOTOS_BY_OBJET['nouveau-1'] = [{id: 'pn', storage_path: 'x/recto.webp', label: 'Recto'}];
            switchView('dashboard');
        }""")
        await gpage.click('nav.tabs button[data-view="galerie"]')
        await gpage.wait_for_timeout(500)
        caps = await gpage.evaluate("() => [...document.querySelectorAll('#igGallery .ig-tile-caption')].map(e => e.textContent)")
        check("galerie : un objet ajouté prend sa place alphabétique (et non la fin)", caps[0] == 'Aaa nouvel objet' and caps[1] == 'Alpha', str(caps[:3]))
        # « Mélanger » donne un autre ordre, avec les mêmes objets
        avant = sorted(caps)
        await gpage.click("#galerieShuffleBtn")
        await gpage.wait_for_timeout(300)
        melange = await gpage.evaluate("() => [...document.querySelectorAll('#igGallery .ig-tile-caption')].map(e => e.textContent)")
        check("galerie : « Mélanger » garde les mêmes photos", sorted(melange) == avant)
        # photo agrandie : aucun texte d'aide par-dessus
        await gpage.evaluate("() => showFiche(ALL_OBJETS[0].uid)")
        await gpage.wait_for_timeout(500)
        await gpage.evaluate("""() => {
            LIGHTBOX_PHOTOS = [{label: 'Recto', url: 'data:image/gif;base64,R0lGODlhAQABAAAAACw='}];
            LIGHTBOX_INDEX = 0;
            document.getElementById('lightbox').classList.add('active');
            showLightboxImage();
        }""")
        await gpage.wait_for_timeout(300)
        texte = await gpage.evaluate("() => document.getElementById('lightbox').innerText")
        check("photo agrandie : plus de texte « Cliquer sur la photo pour voir en taille réelle »",
              "taille réelle" not in texte and await gpage.evaluate("() => !document.querySelector('#lightbox .zoom-hint')"), repr(texte))
        await gpage.evaluate("() => toggleZoom({stopPropagation(){}})")
        texte = await gpage.evaluate("() => document.getElementById('lightbox').innerText")
        check("photo en taille réelle : toujours aucun texte d'aide", "taille réelle" not in texte, repr(texte))
        check("galerie / photo agrandie : aucune erreur JavaScript", not gerrs, str(gerrs))
        await gpage.close()

        await browser.close()
    if FAILURES:
        print(f"\n{len(FAILURES)} échec(s) :", *FAILURES, sep="\n - ")
        raise SystemExit(1)
    print("\nTous les tests de corrections sont passés.")


asyncio.run(main())
