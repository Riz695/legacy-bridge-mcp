      *================================================================*
      * PAYROLL.CPY   ACME INDUSTRIAL SUPPLY - PAYROLL MASTER RECORD   *
      * WRITTEN 1991-04-12 BY D.KOWALSKI   LAST CHANGE 2009-08-30      *
      * RECORD LENGTH 100, FIXED, EBCDIC ON HOST / ASCII ON EXTRACT    *
      *================================================================*
       01  PAYROLL-REC.
           05  EMP-ID              PIC 9(6).
           05  EMP-LAST-NM         PIC X(15).
           05  EMP-FIRST-NM        PIC X(12).
           05  DEPT-CD             PIC X(4).
           05  JOB-TITLE           PIC X(20).
           05  HIRE-DT             PIC 9(8).
           05  ANNUAL-SAL          PIC 9(7)V99.
           05  YTD-GROSS           PIC 9(7)V99.
           05  YTD-ADJ             PIC S9(5)V99.
           05  EMP-STAT            PIC X(1).
           05  FILLER              PIC X(9).
