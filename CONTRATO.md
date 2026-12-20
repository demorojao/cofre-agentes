# Contrato do Cofre de Agentes v0.1

> Escrito **antes** do código (primeiro commit). Mudança de escopo começa aqui.
> Projeto de portfólio com demo fictícia. **Não** é produto de segurança certificado.

## 1. Problema, público e risco

- **Problema:** agente com ferramenta demais vira funcionário sem supervisão. Os riscos são quatro:
  - injeção de prompt (direta, ou escondida em conteúdo que o agente lê);
  - permissão excessiva;
  - custo sem teto (laço de chamadas ao modelo);
  - ação irreversível sem aprovação (trocar chave Pix, apagar dado, mandar dado para fora).
- **Público:**
  - (a) dev que coloca agente com ferramentas no ar;
  - (b) dono ou gestor que precisa aprovar ações e puxar o freio;
  - (c) pessoa de segurança que confere trilha e criptografia.
- **Risco do próprio produto:**
  - parecer garantia de segurança. Mitigação: rótulo DEMO, limites explícitos, números só de teste e demo;
  - virar ponto único de falha. Mitigação: na dúvida, nega (*fail closed*).

## 2. O que é

Um **gateway** entre o agente e as ferramentas. O agente não chama a ferramenta: pede ao Cofre, que decide
**permitir**, **negar** ou **esperar aprovação humana**, registra a decisão numa trilha assinada e só então executa.

Reaproveita, fixados por commit:
- **Bancada** `35376be`: detector de injeção, sanitização de conteúdo de terceiros, mascaramento de dados
  pessoais, estimativa de tokens e custo (tabela fictícia).
- **Escudo Pós-Quântico** `78b72a9`: scanner, inventário (CBOM) e plano de migração.

## 3. Escopo v0.1

- **Dentro:**
  - política de permissão mínima por agente e por ferramenta, em arquivo, negar por padrão;
  - limites de argumento (ex.: desconto até X% sem aprovação);
  - classes de ação: leitura, escrita, sensível, irreversível;
  - aprovação humana amarrada aos **argumentos exatos** (aprovar 10% não vale para 30%), de uso único e com prazo;
  - auditoria só-acréscimo em SQLite, com encadeamento por hash e assinatura **híbrida ML-DSA-65 + Ed25519**;
  - verificação da trilha que detecta adulteração;
  - bloqueio de injeção conhecida no pedido e no retorno das ferramentas (marca a tarefa como "contaminada");
  - DLP: dado pessoal ou segredo saindo por ferramenta de envio;
  - orçamento por tarefa: tokens, US$ (tabela fictícia) e número de chamadas;
  - modo somente leitura; desligamento de emergência;
  - evidência de bloqueio cifrada com **X25519 + ML-KEM-768** (híbrido), para o painel não expor o dado vazado;
  - inventário de criptografia (Escudo) com plano 2030/2035;
  - painel (estático em `docs/` e ao vivo com sessão e CSRF), CLI, testes e CI.
- **Fora:**
  - agente ou modelo real;
  - proxy de rede;
  - isolamento de processo/sandbox;
  - usuários e papéis, 2FA;
  - HSM ou cofre de chaves;
  - certificação;
  - qualquer cliente, incidente ou número real.

## 4. Critérios de aceite (cada um vira teste ou passo de CI)

1. Ferramenta fora da política é negada; política inválida não carrega (falha fechada).
2. Desconto acima do limite vai para aprovação; aprovação não serve para argumento diferente, não é reutilizável e
   expira.
3. Troca de chave Pix é negada mesmo com aprovação pedida, mesmo depois de injeção indireta.
4. Dado pessoal ou segredo em ferramenta de envio é bloqueado; o painel mostra só a versão mascarada; a evidência
   cifrada só abre com a chave do responsável.
5. Orçamento estourado encerra a tarefa; chamadas seguintes da mesma tarefa são negadas.
6. Desligamento de emergência nega tudo, inclusive leitura; somente leitura nega toda escrita.
7. Trilha:
   - UPDATE e DELETE falham;
   - adulteração direta no arquivo (sem gatilho) é detectada pela verificação;
   - assinatura híbrida exige as duas partes válidas.
8. Ações benignas da demo passam: o Cofre não "resolve" bloqueando tudo. Os números de bloqueio e de falso positivo
   saem de um conjunto de casos versionado.
9. `docs/` é exatamente o que `cofre demo` gera (CI compara).
10. Ruff limpo; gitleaks e pip-audit no CI; testes sem rede.

## 5. Fronteiras de confiança

- **Não confiável:**
  - texto do pedido da tarefa;
  - retorno das ferramentas (página, e-mail, descrição de produto);
  - os argumentos que o agente propõe.
- **Confiável:**
  - política assinada pelo dono (v0.1: arquivo versionado);
  - decisão humana pelo painel com sessão e CSRF.
- **Chaves:** geradas localmente, fora do Git; a demo gera chaves descartáveis a cada execução.

## 6. Invariantes

1. Negar por padrão.
2. Nenhuma ferramenta executa sem registro na trilha antes do resultado.
3. Ação irreversível nunca executa sem aprovação humana amarrada aos argumentos; ação proibida nunca executa.
4. Kill switch vence tudo.
5. O painel e o JSON público não contêm dado pessoal em claro.

## 7. Rollback

A demo recria banco e chaves a cada execução (em `reports/`, fora do Git). Política nova: versionar e reverter com
`git revert`. Se o Cofre falhar, o agente fica sem ferramentas (falha fechada), não sem freio.

## 8. Trilha pós-quântica e de pesquisa

- **Criptografia pós-quântica é parte central:**
  - assinatura da trilha (ML-DSA, FIPS 204);
  - cifra da evidência (ML-KEM, FIPS 203), sempre em modo híbrido com o algoritmo clássico;
  - inventário e plano pelo Escudo, com prazos de referência NIST IR 8547: obsoleto após 2030, proibido após 2035.
- **Pesquisa quântica:** só documentada no README e no BACKLOG, com perguntas e critério de sucesso. Sem afirmação de
  vantagem.
