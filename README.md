# Nomad

Assistente de segurança e gerenciamento de arquivos para Windows, com IA local que roda 100% offline.
Detecta vírus, mineradoras, ransomware e persistência escondida, explica o que encontrou e só age com a sua aprovação.

Created by: brunovrl08

## Baixar

Baixe o **`NomadSetup.exe`** da versão mais nova em [Releases](https://github.com/brunovrl08/nomad/releases) e abra. Ele instala o Nomad só para você, em `%LOCALAPPDATA%\Nomad`, sem pedir administrador, e cria os atalhos **Nomad** e **Atualizar Nomad**. Na primeira abertura, o Nomad baixa a IA certa para o seu PC.

As versões **oficiais** ficam em [Releases](https://github.com/brunovrl08/nomad/releases). Só elas têm a assinatura do autor, feita pelo GitHub deste repositório. O Nomad confere essa assinatura sozinho e mostra **OFICIAL** ou **NÃO OFICIAL** na abertura e no `/status`.

## Código-fonte

- `NOMAD/` é o próprio Nomad. A documentação completa está em [NOMAD/README.md](NOMAD/README.md).
- `construir.py` gera o Nomad (a distribuição pública, a única desde a 7.9) a partir do código-fonte.
- `python_portatil.py`, `montar_instalador.py` e `instalador/nomad.iss` montam o instalador (só no GitHub Actions; ver [PUBLICAR.md](PUBLICAR.md)).

Qualquer pessoa pode estudar, alterar e redistribuir o código, nos termos da licença GPL-3.0. Versões alteradas funcionam, mas aparecem sempre como **NÃO OFICIAL**: só este repositório consegue assinar uma versão oficial.

## Code signing policy

Ver [CODE_SIGNING.md](CODE_SIGNING.md): o que é assinado, quem aprova e a política de privacidade.

## Licença

[GPL-3.0](LICENSE). Quem distribuir uma versão alterada precisa publicar o código dela também.
