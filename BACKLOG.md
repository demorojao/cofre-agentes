# Backlog (o que a v0.1 não tem)

Ordem: o que bloqueia uso real primeiro.

## Antes de qualquer uso real (hardening obrigatório)

- **Isolamento:** o agente não pode ter outro caminho até as ferramentas (credenciais só no Cofre, rede de saída
  fechada, processo isolado). Sem isso, o Cofre é um portão com muro baixo.
- **Chaves:** HSM ou cofre de chaves, rotação com evento na trilha, separação entre quem assina a trilha e quem guarda a
  chave da evidência.
- **Âncora externa da trilha:** publicar a cabeça da corrente periodicamente fora do servidor (outro sistema, e-mail
  ao responsável, carimbo de tempo). Sem isso, apagar os últimos eventos passa.
- **Identidade:** usuários, papéis (quem aprova o quê), 2FA, sessão revogável no servidor, dupla aprovação para ação
  irreversível.
- **Retenção e LGPD:** prazo de guarda da trilha e da evidência; como atender pedido de exclusão numa trilha
  só-acréscimo (ex.: apagar a chave da evidência daquele titular, *crypto-shredding*).
- **Deploy:** HTTPS com grupo híbrido, backup, alerta quando o desligamento de emergência é ligado.

## Detectores

- Injeção por paráfrase (LAC-003) e dado ofuscado (LAC-001, LAC-002): avaliar classificador treinado, com conjunto
  de avaliação separado de quem escreve a regra.
- Escopo por dono do recurso, não pelo argumento (LAC-004): o Cofre consultar o dono do pedido antes de permitir.
- DLP por contexto: permitir o CPF do próprio cliente indo para o próprio cliente.

## Produto

- Política assinada (ML-DSA) e versionada pelo painel, com diff e aprovação.
- Limite de tarefas por agente por hora; orçamento por dia.
- Medir o custo do pós-quântico: tamanho da trilha por evento (3.309 bytes de ML-DSA-65) e tempo de assinatura;
  testar assinatura em lote ou árvore de Merkle.
- Integrar com o [Balcão](https://github.com/demorojao/balcao-atendimento) e a
  [Central](https://github.com/demorojao/central-operacoes-agentes): o gateway do Balcão passaria a chamar o Cofre.

## Pesquisa quântica (só com pergunta e critério escritos antes)

- Assinatura em lote ou Merkle mantendo a detecção de adulteração com 10× menos bytes por evento.
- SLH-DSA (FIPS 205) para a raiz de confiança: tamanho e tempo contra ML-DSA.
- Otimização com quântico ou inspirada em quântico só com solver clássico forte como base. A Central mediu rotas de
  entrega e não achou vantagem.
- Acompanhar ML-DSA em JOSE/JWT e certificados X.509 pós-quânticos.
