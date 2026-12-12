# Como publicar uma versão oficial

Só este repositório consegue assinar uma versão oficial do Nomad. A chave secreta existe apenas como segredo do GitHub, e o GitHub Actions só a usa depois da sua aprovação.

## Uma vez só: preparar a assinatura

### 1. Gerar a chave

No seu PC, numa cópia deste repositório:

```
python gerar_chave.py
```

Aparecem duas linhas longas:

- **CHAVE SECRETA:** vai para o GitHub no passo 2. Não salve em arquivo, não mande por mensagem, não tire print.
- **CHAVE PÚBLICA:** vai para `NOMAD/nomad/chave_publica.py`. Não é segredo.

Se você gerar outra chave depois, as cópias já instaladas deixam de aceitar as suas atualizações. Gere uma vez só.

### 2. Criar o ambiente "assinatura" no GitHub

1. No repositório, abra **Settings → Environments → New environment**, com o nome `assinatura`.
2. Em **Deployment protection rules**, marque **Required reviewers** e adicione você (`brunovrl08`). Deixe **Prevent self-review** desmarcado, senão você não consegue aprovar a própria versão.
3. Em **Deployment branches and tags**, escolha **Selected branches and tags** e adicione a regra de **tag** `v*`.
4. Em **Environment secrets → Add environment secret**, crie `NOMAD_CHAVE_ASSINATURA` e cole a chave secreta. Salve e feche a janela do `gerar_chave.py`.

### 3. Pôr a chave pública no código

Troque o valor em `NOMAD/nomad/chave_publica.py` pela chave pública e envie para o `main`.

### 4. Proteger a conta

- **2FA ligado** na sua conta do GitHub. A segurança da assinatura é a segurança dessa conta.
- Não dê acesso de escrita ao repositório para ninguém que você não confie totalmente.

## A cada versão

1. Atualize `VERSAO` em `NOMAD/nomad/__init__.py` (dois números, ex.: `7.6`).
2. Escreva as novidades em `CHANGELOG.md`, numa seção `## 7.6`.
3. Leve para o `main` (pull request) e espere o fluxo **Testes** ficar verde.
4. No site do GitHub, abra **Releases → Draft a new release**:
   - em **Choose a tag**, digite `v7.6` e clique em **Create new tag: v7.6 on publish** (alvo: `main`);
   - o título e o texto podem ficar vazios: o GitHub Actions preenche com o CHANGELOG;
   - clique em **Publish release**.
5. Em **Actions → Publicar versão oficial**, espere os testes e clique em **Review deployments → assinatura → Approve and deploy**.
6. Pronto: `NOMAD_7.6.nomad` aparece anexado à Release, assinado. O `/atualizar` de todo mundo encontra a versão nova.

Se a tag não bater com a `VERSAO` do código, ou a chave secreta não bater com a chave pública do código, nada é anexado. Nesse caso, apague a Release e a tag, corrija e publique de novo.
