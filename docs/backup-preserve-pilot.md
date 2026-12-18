# Backup pre-migrazione senza pruning

L'operazione amministrativa POST /api/backup/jobs accetta in questo pilota il campo opzionale `preserve_existing: true`, solo con `kind: "backup"`. Conserva gli snapshot già esistenti: il job di backup usa le stesse sorgenti, gli stessi lock, dump e credenziali, ma non registra la fase di retention automatica. Le esecuzioni precedenti e il default di retention non cambiano. Un backup con questo flag non è automaticamente una verifica o un ripristino; bisogna verificare separatamente il nuovo snapshot e ripristinare file in una destinazione isolata.

Non eseguire il backup sul repository reale durante il collaudo. Non applicare pruning al punto di recupero precedente prima di avere prova di ripristino e decisione esplicita sul piano di conservazione. Il Pannello/Homarr dovrà rendere visibile il flag, oppure l'operatore amministrativo dovrà invocare l'API con le proprie credenziali native.

Il test unitario controlla che non venga accodata la retention, inclusi i backup con avvisi. Non modifica container o dati reali.
