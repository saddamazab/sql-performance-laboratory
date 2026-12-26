-- Optional SQL Server 2019+ experiment. Run the entire batch in a fresh session.
-- Enable Include Actual Execution Plan in SSMS. No persistent objects are used.
SET NOCOUNT ON;
CREATE TABLE #QuoteGridLab (
    Id int NOT NULL PRIMARY KEY,
    TenantId int NOT NULL,
    QuoteStatus varchar(12) NOT NULL,
    CreatedS int NOT NULL,
    PremiumCents int NOT NULL,
    ResponseJson nvarchar(max) NOT NULL
);
;WITH Digit(n) AS (
    SELECT n FROM (VALUES (0),(1),(2),(3),(4),(5),(6),(7),(8),(9)) AS d(n)
), Numbers(i) AS (
    SELECT 1+a.n+10*b.n+100*c.n+1000*d.n+10000*e.n
    FROM Digit a CROSS JOIN Digit b CROSS JOIN Digit c CROSS JOIN Digit d CROSS JOIN Digit e
    WHERE e.n < 3
)
INSERT INTO #QuoteGridLab
SELECT i, CASE WHEN i%2 = 1 THEN 1 ELSE 2+(i/2)%7 END,
       CASE WHEN i%5 = 0 THEN 'declined' ELSE 'issued' END,
       1700000000+i/16, 50000+i%7000,
       CONCAT(N'{"reference":"Q', i, N'","detail":"', REPLICATE(N'x',1024), N'"}')
FROM Numbers;

DECLARE @Skip int = 11960, @Size int = 40, @Stamp int, @Last int;
SELECT @Stamp = CreatedS, @Last = Id
FROM #QuoteGridLab WHERE TenantId=1 AND QuoteStatus='issued'
ORDER BY CreatedS DESC, Id DESC OFFSET (@Skip-1) ROWS FETCH NEXT 1 ROW ONLY;

SET STATISTICS IO, TIME ON;
-- 1. A detail response repeated across a list.
SELECT Id, CreatedS, PremiumCents, ResponseJson
FROM #QuoteGridLab WHERE TenantId=1 AND QuoteStatus='issued'
ORDER BY CreatedS DESC, Id DESC OFFSET @Skip ROWS FETCH NEXT @Size ROWS ONLY;

-- 2. Same sort, smaller projection.
SELECT Id, CreatedS, PremiumCents
FROM #QuoteGridLab WHERE TenantId=1 AND QuoteStatus='issued'
ORDER BY CreatedS DESC, Id DESC OFFSET @Skip ROWS FETCH NEXT @Size ROWS ONLY;

SET STATISTICS IO, TIME OFF;
CREATE INDEX IX_Grid ON #QuoteGridLab(TenantId,QuoteStatus,CreatedS DESC,Id DESC)
INCLUDE (PremiumCents);
SET STATISTICS IO, TIME ON;

-- 3. Measure the cost of walking past earlier rows.
SELECT Id, CreatedS, PremiumCents
FROM #QuoteGridLab WHERE TenantId=1 AND QuoteStatus='issued'
ORDER BY CreatedS DESC, Id DESC OFFSET @Skip ROWS FETCH NEXT @Size ROWS ONLY;

-- 4. Cursor from the preceding page. Inspect rows read versus rows returned.
SELECT TOP (@Size) Id, CreatedS, PremiumCents
FROM #QuoteGridLab WHERE TenantId=1 AND QuoteStatus='issued'
AND (CreatedS < @Stamp OR (CreatedS=@Stamp AND Id<@Last))
ORDER BY CreatedS DESC, Id DESC OPTION (RECOMPILE);

SELECT ResponseJson FROM #QuoteGridLab WHERE TenantId=1 AND Id=3;
SET STATISTICS IO, TIME OFF;
DROP TABLE #QuoteGridLab;
