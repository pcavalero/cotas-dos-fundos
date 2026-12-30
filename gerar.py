#!/usr/bin/env python3
"""Transforma os informes diários da CVM em arquivos pequenos, fáceis de baixar no celular.

Uso: python3 -I gerar.py <pasta de saída> <pasta de trabalho> [primeiro mês, 2021-01]

Saída:
  fundos.json        quem são: chave, nome, nome curto, classe (a ordem vale para os outros)
  mensal.bin         a última cota de cada mês, de cada fundo
  diario/AAAA-MM.bin as cotas de cada dia do mês, para achar a do dia da aplicação
  LICENCA.txt        fonte e licença, exigidas pela ODbL

Os .bin são deflate sem cabeçalho de uma matriz fundo × data em
Float32, com os bytes separados por posição, que comprime melhor. Zero: sem cota.
Os meses fechados há mais de um ano não mudam na CVM e ficam na pasta de trabalho.
"""
import array, concurrent.futures as cf, csv, datetime, io, json, os, re, sys, urllib.request, zipfile, zlib

BASE = "https://dados.cvm.gov.br/dados/FI"
MINIMO_DE_COTISTAS = 50


def baixar(url):
    pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(pedido, timeout=90) as r:
                return r.read()
        except Exception:
            if tentativa == 2:
                raise


def linhas(dados, parte=""):
    z = zipfile.ZipFile(io.BytesIO(dados))
    for item in z.infolist():
        if parte in item.filename:
            with z.open(item) as h:
                yield from csv.DictReader(io.TextIOWrapper(h, "latin-1"), delimiter=";", quoting=csv.QUOTE_NONE)


def ler_mes(mes, trabalho):
    """{chave: {dia: cota}} e {chave: cotistas}. A chave é o CNPJ, mais a subclasse se houver."""
    guardado = f"{trabalho}/{mes}.json.z"
    ano, m = map(int, mes.split("-"))
    hoje = datetime.date.today()
    idade = hoje.year * 12 + hoje.month - ano * 12 - m
    if os.path.exists(guardado) and idade > 12:
        return json.loads(zlib.decompress(open(guardado, "rb").read()))
    cotas, cotistas = {}, {}
    for l in linhas(baixar(f"{BASE}/DOC/INF_DIARIO/DADOS/inf_diario_fi_{ano}{m:02d}.zip")):
        chave = re.sub(r"\D", "", l.get("CNPJ_FUNDO_CLASSE") or l["CNPJ_FUNDO"])
        if l.get("ID_SUBCLASSE"):
            chave += ":" + l["ID_SUBCLASSE"]
        cota = float(l["VL_QUOTA"] or 0)
        if cota <= 0 or not l["DT_COMPTC"].startswith(mes):
            continue
        cotas.setdefault(chave, {})[int(l["DT_COMPTC"][8:])] = cota
        cotistas[chave] = int(float(l["NR_COTST"] or 0))
    # Só quem interessa a uma pessoa física: fundo de um cotista só enche o arquivo.
    fica = {k for k, n in cotistas.items() if n >= 20}
    r = [{k: v for k, v in cotas.items() if k in fica}, {k: n for k, n in cotistas.items() if k in fica}]
    open(guardado, "wb").write(zlib.compress(json.dumps(r, separators=(",", ":")).encode(), 6))
    return json.loads(json.dumps(r))


SOBRA = re.compile(r"""\b(?:FUNDOS? DE INVESTIMENTOS?(?: FINANCEIROS?)?(?: EM)?(?: AÇÕES(?= RESP|$))?|FUNDO DE INV\.?|CLASSES? (?:ÚNICA )?DE (?:INVESTIMENTOS?|INV\.?|COTAS|FUNDOS?)|CLASSE ÚNICA|
    COTAS DE (?:FUNDOS?|CLASSES?)|EM COTAS|DE COTAS|INVESTIMENTO EM|FI FINANCEIRO|F\.?I\.?F\.?|F\.?I\.?C\.?|C\.?I\.?C\.?|FICFI[FMA]?|FIC-?FI[FMA]?|FI[MA]|FICFIM|FI|CI|
    RESPONSABILIDADE LIMITADA|RESP\.? ?(?:LIMITADA|LTDA\.?|LIM\.?)|RESPONSABILIDADE|LIMITADA|FINANCEIROS?|SUBCLASSE)(?!\w)""".replace("\n    ", ""))
LIGACAO = r"(?:DE|DA|DO|EM|COTAS|CLASSES?|FUNDOS?|INVESTIMENTOS?|INV)"
MINUSCULAS = {"DE", "DA", "DO", "DAS", "DOS", "E", "EM", "PARA", "COM", "A", "O"}


def nome_curto(nome):
    """De "ITAÚ AÇÕES BLUE FUNDO DE INVESTIMENTO ... RESP LIMITADA" para "Itaú Ações Blue"."""
    n = re.sub(r"\s+", " ", re.sub(r"[-–—,()]", " ", nome.upper()))
    n = n.replace("INVESTIMENTO EM AÇÕES", "AÇÕES").replace("CLASSE DE AÇÕES", "AÇÕES").replace("FUNDO DE AÇÕES", "AÇÕES").replace("CRÉDITO PRIVADO", "CRED PRIVADO")
    n = SOBRA.sub(" ¦ ", n)
    # O que ligava os termos legais ao nome também sai: "FIC DE CLASSE DE FIF RENDA FIXA".
    antes = None
    while antes != n:
        antes = n
        n = re.sub(rf"¦ +{LIGACAO}(?= |$)|(?<= ){LIGACAO} +¦|¦ +¦", "¦", n)
    palavras = n.replace("¦", " ").split()
    while palavras and palavras[-1] in MINUSCULAS:
        palavras.pop()
    while palavras and palavras[0] in MINUSCULAS:
        palavras.pop(0)
    limpas = [p for i, p in enumerate(palavras) if i == 0 or p != palavras[i - 1]]
    limpas = [p for i, p in enumerate(limpas) if not (p in MINUSCULAS and i + 1 < len(limpas) and limpas[i + 1] in MINUSCULAS)]
    sigla = lambda p: len(p) <= 2 or not re.search(r"[AEIOUÁÉÍÓÚÂÊÔÃÕY]", p) or re.search(r"\d", p) or p in {"IMA", "IBRX", "FGTS", "ESG", "CDI", "IPCA", "ETF", "BDR", "XP", "BTG", "UBS", "ASA", "ARX", "IRF", "FIA", "USD", "EUA", "II", "III", "VII", "VIII"}
    feitas = [p.lower() if p in MINUSCULAS and i else p if sigla(p) else p.capitalize() for i, p in enumerate(limpas)]
    return " ".join(feitas).replace("Cred Privado", "Crédito Privado") if len(feitas) > 1 else " ".join(nome.split()).title()


def matriz(valores):
    a = array.array("f", valores)
    if sys.byteorder == "big":
        a.byteswap()
    b = a.tobytes()
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(b"".join(b[i::4] for i in range(4))) + c.flush()


def gravar(caminho, valores):
    """Devolve o Adler-32 do arquivo: quem baixa confere se ele é o desta lista de fundos."""
    dados = matriz(valores)
    open(caminho, "wb").write(dados)
    return zlib.adler32(dados)


def main():
    saida, trabalho = sys.argv[1], sys.argv[2]
    primeiro = sys.argv[3] if len(sys.argv) > 3 else "2021-01"
    os.makedirs(saida + "/diario", exist_ok=True)
    os.makedirs(trabalho, exist_ok=True)
    pagina = baixar(BASE + "/DOC/INF_DIARIO/DADOS/").decode("latin-1")
    meses = sorted({f"{a}-{m}" for a, m in re.findall(r"inf_diario_fi_(\d{4})(\d\d)\.zip", pagina)})
    meses = [m for m in meses if m >= primeiro]
    esperados = [f"{i // 12}-{i % 12 + 1:02d}" for i in range(int(meses[0][:4]) * 12 + int(meses[0][5:]) - 1, int(meses[-1][:4]) * 12 + int(meses[-1][5:]))]
    if meses != esperados:
        sys.exit(f"faltam meses na CVM: {sorted(set(esperados) - set(meses))}")

    with cf.ProcessPoolExecutor(3) as grupo:
        dados = dict(zip(meses, grupo.map(ler_mes, meses, [trabalho] * len(meses))))

    # Quem tem gente dentro agora: nos dois últimos meses, porque o corrente pode mal ter começado.
    atuais = {}
    for mes in meses[-2:]:
        atuais.update(dados[mes][1])
    registro = baixar(BASE + "/CAD/DADOS/registro_fundo_classe.zip")
    classes, por_id = {}, {}
    for l in linhas(registro, "registro_classe"):
        cnpj = re.sub(r"\D", "", l["CNPJ_Classe"]).zfill(14)
        classes[cnpj] = por_id[l["ID_Registro_Classe"]] = l
    subclasses = {l["ID_Subclasse"]: l for l in linhas(registro, "registro_subclasse")}
    fundos = []
    for chave, n in atuais.items():
        cnpj, _, sub = chave.partition(":")
        classe = classes.get(cnpj)
        if n < MINIMO_DE_COTISTAS or not classe or classe["Exclusivo"] == "S":
            continue
        s = subclasses.get(sub, {})
        nome = s.get("Denominacao_Social") or classe["Denominacao_Social"]
        # Previdência fica de fora: a cota é da seguradora, não de quem aplica.
        if s.get("Previdenciario") == "S" or re.search(r"PREV|\bFAPI\b|\bVGBL\b|\bPGBL\b|APOSENTADORIA", nome.upper()):
            continue
        nome = " ".join(nome.split())
        if re.fullmatch(r"SUBCLASSE \S+", nome.upper()):
            nome = f"{classe['Denominacao_Social']} {nome[10:]}"
        fundos.append({"c": chave, "n": nome, "a": nome_curto(nome), "t": classe["Classificacao"], "q": n})
    fundos.sort(key=lambda f: (-f["q"], f["c"]))
    if len(fundos) < 2000:
        sys.exit(f"só {len(fundos)} fundos: a CVM mudou o arquivo?")

    ultimo_dia = max(d for v in dados[meses[-1]][0].values() for d in map(int, v))
    mensal = [0.0 if not (v := dados[m][0].get(f["c"])) else v[max(v, key=int)] for f in fundos for m in meses]
    somas = {"mensal": gravar(saida + "/mensal.bin", mensal)}
    dias = {}
    for m in meses:
        # Dia com quase nenhum fundo é informe errado (feriado, fim de semana).
        conta = {}
        for f in fundos:
            for d in dados[m][0].get(f["c"], ()):
                conta[int(d)] = conta.get(int(d), 0) + 1
        dias[m] = sorted(d for d, n in conta.items() if n >= max(conta.values()) * 0.2)
        somas[m] = gravar(f"{saida}/diario/{m}.bin", [dados[m][0].get(f["c"], {}).get(str(d), 0.0) for f in fundos for d in dias[m]])
    for f in fundos:
        del f["q"]
    json.dump({"versao": 1, "ate": f"{meses[-1]}-{ultimo_dia:02d}", "meses": meses, "dias": dias, "somas": somas, "fundos": fundos},
              open(saida + "/fundos.json", "w"), ensure_ascii=False, separators=(",", ":"))
    open(saida + "/LICENCA.txt", "w").write(
        "Contém informações do Portal de Dados Abertos da CVM (dados.cvm.gov.br), Informe Diário e Registro de Fundos,\n"
        "disponibilizadas sob a Open Database License (ODbL): https://opendatacommons.org/licenses/odbl/1-0/\n"
        "Esta base derivada está sob a mesma licença. Programa: última cota de cada mês e cotas diárias dos fundos com 50 ou mais cotistas.\n")
    print(len(fundos), "fundos,", len(meses), "meses, até", meses[-1], ultimo_dia)


if __name__ == "__main__":
    main()
