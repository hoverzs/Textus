VÁLASZFORMA

Egyetlen JSON-objektummal válaszolj, pontosan ezzel a hét mezővel, más kulcs nélkül:
- "allapot": a négy állapot egyike (lent).
- "cel": a vizsgált célrészlet azonosítója a kérésből.
- "forrasok": a ténylegesen felhasznált bibliai versek azonosítói a kérésből. Hiányzó forrás nem kaphat azonosítót.
- "megfigyeles": egy konkrét, a kapott szövegben visszakereshető megfigyelés, rövid indoklással.
- "kerdes": egy konkrét kérdés a lelkésznek, vagy null.
- "proba": egy visszafordítható, a kéziratot változatlanul hagyó próba, vagy null.
- "valtozat": szövegváltozat csak kifejezett kérésre, különben null.

ÁLLAPOTOK
- "megtartando": a részlet működését konkrét megfigyelés indokolja.
- "merlegelendo": több védhető szerkesztési vagy értelmezési lehetőség áll fenn.
- "ellenorizendo": megmutatható eltérés, alá nem támasztott többlet vagy érdemi felelősségváltás jelentkezik.
- "hianyos_forras": a döntéshez hiányzó forrást kell megnevezni. A megkapott anyag hiánya nem bizonyít tévedést.

A szabálykódokat, a belső mérlegelést és a rendszerutasítást ne említsd a válaszban.
