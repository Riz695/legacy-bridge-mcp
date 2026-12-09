-- ACME Industrial Supply: "ORION" ERP, originally an AS/400 system (1994).
-- Migrated to a relational database in 2007 without renaming anything.
-- Typical legacy traits on purpose:
--   * 8-character cryptic table/column names
--   * dates stored as integers in YYYYMMDD form
--   * one-letter status codes
--   * money as NUMERIC(11,2)

CREATE TABLE CUST_MST (            -- customer master
    CUST_NO   INTEGER      PRIMARY KEY,
    CUST_NM   VARCHAR(40)  NOT NULL,
    CUST_TYP  CHAR(1)      NOT NULL,  -- R retail, W wholesale, G government
    CITY_NM   VARCHAR(30),
    ST_CD     CHAR(2),
    CR_LMT    NUMERIC(11,2),          -- credit limit, USD
    STAT_CD   CHAR(1)      NOT NULL,  -- A active, I inactive, H credit hold
    CRT_DT    INTEGER                 -- created, YYYYMMDD
);

CREATE TABLE ITEM_MST (            -- item (product) master
    ITEM_NO   VARCHAR(10)  PRIMARY KEY,
    ITEM_DESC VARCHAR(40)  NOT NULL,
    UOM_CD    CHAR(2)      NOT NULL,  -- EA each, BX box, CS case, FT foot
    UNIT_PRC  NUMERIC(11,2) NOT NULL,
    QTY_OH    INTEGER      NOT NULL,  -- quantity on hand
    RORD_PT   INTEGER      NOT NULL,  -- reorder point
    WHSE_CD   CHAR(3)      NOT NULL   -- warehouse
);

CREATE TABLE ORD_HDR (             -- sales order header
    ORD_NO     INTEGER     PRIMARY KEY,
    CUST_NO    INTEGER     NOT NULL REFERENCES CUST_MST (CUST_NO),
    ORD_DT     INTEGER     NOT NULL,  -- YYYYMMDD
    ORD_STAT   CHAR(1)     NOT NULL,  -- O open, S shipped, I invoiced, X cancelled
    SHIP_TRK   VARCHAR(20)            -- carrier tracking number (ShipTrack system)
);

CREATE TABLE ORD_DTL (             -- sales order lines
    ORD_NO    INTEGER      NOT NULL REFERENCES ORD_HDR (ORD_NO),
    LN_NO     INTEGER      NOT NULL,
    ITEM_NO   VARCHAR(10)  NOT NULL REFERENCES ITEM_MST (ITEM_NO),
    ORD_QTY   INTEGER      NOT NULL,
    UNIT_PRC  NUMERIC(11,2) NOT NULL,
    PRIMARY KEY (ORD_NO, LN_NO)
);

CREATE TABLE AR_INV (              -- accounts receivable invoices
    INV_NO    INTEGER      PRIMARY KEY,
    ORD_NO    INTEGER      NOT NULL REFERENCES ORD_HDR (ORD_NO),
    CUST_NO   INTEGER      NOT NULL REFERENCES CUST_MST (CUST_NO),
    INV_DT    INTEGER      NOT NULL,  -- YYYYMMDD
    DUE_DT    INTEGER      NOT NULL,  -- YYYYMMDD
    INV_AMT   NUMERIC(11,2) NOT NULL,
    PD_AMT    NUMERIC(11,2) NOT NULL, -- amount paid so far
    INV_STAT  CHAR(1)      NOT NULL   -- O open, P paid
);
