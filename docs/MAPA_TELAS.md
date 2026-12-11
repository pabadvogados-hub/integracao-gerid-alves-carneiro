# Sessão de mapeamento (com a Dra. Fabiana, ~30 min)

1. `python -m gerid login`: ela entra com o gov.br
2. `python -m gerid mapear`: ela navega e aperta ENTER no terminal a cada tela nova:
   - [ ] Tela de entrada, depois do login
   - [ ] Lista de requerimentos/tarefas do escritório (com filtro de "todos", se houver)
   - [ ] Página 2 da lista (para o robô aprender a paginação)
   - [ ] Um requerimento **em exigência** (onde aparecem o texto e o prazo)
   - [ ] A aba/área de **documentos e comunicações** desse requerimento
   - [ ] Só olhar onde fica o "Cumprir exigência". **Não clicar** (fase 2, só mapear)
   - digitar `fim`
3. Abrir `saida/mapa_*.md` e criar o `telas.local.json` com:
   - `lista.url`: endereço da lista
   - `colunas`: se algum cabeçalho real não estiver nos sinônimos
   - `estrategia: "api"`, `api.url`, `api.caminho_lista` e `campos_api`, se o mapa mostrar uma API JSON com a lista
   - `seguranca.posts_de_consulta`: se a lista vier por POST de pesquisa
   - `documentos.url_detalhe` (com `{protocolo}`) ou deixar o link da linha
4. `python -m gerid consultar --ver` e conferir o CSV com ela

Exemplo de `telas.local.json`:

```json
{
  "lista": {"url": "https://.../tarefas"},
  "colunas": {"protocolo": ["Nº da Tarefa"]}
}
```
