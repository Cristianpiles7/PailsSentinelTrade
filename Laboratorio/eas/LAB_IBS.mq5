//+------------------------------------------------------------------+
//| LAB_IBS.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: "Internal Bar Strength" IBS = (cierre - minimo) / (maximo - minimo).
//| En indices de acciones, un cierre en la parte baja de la vela (IBS < InpIbsEntrada)
//| tiende a revertir la vela siguiente (efecto documentado en indices de EE. UU.).
//| Compra al abrir la vela siguiente si IBS < entrada y el cierre esta sobre la
//| EMA de tendencia (0 = sin filtro); sale cuando IBS > InpIbsSalida o el cierre
//| supera el maximo anterior, por tiempo o por stop de ATR. Solo largos (InpCortos
//| permite la version simetrica). Sin PST_Control: solo Strategy Tester.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: IBS (fuerza interna de la vela) ---"
input double   InpIbsEntrada    = 0.2;
input double   InpIbsSalida     = 0.8;
input int      InpTrendEma      = 200;   // 0 = sin filtro
input int      InpMaxBars       = 5;
input bool     InpCortos        = false;
input group    "--- Riesgo ---"
input int      InpAtrPeriod     = 14;
input double   InpAtrStopMult   = 2.5;
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901901;

CTrade   trade;
int      hEma = INVALID_HANDLE, hAtr;
datetime ultimaVela = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   if(InpTrendEma > 0) hEma = iMA(_Symbol, PERIOD_CURRENT, InpTrendEma, 0, MODE_EMA, PRICE_CLOSE);
   if(hAtr == INVALID_HANDLE || (InpTrendEma > 0 && hEma == INVALID_HANDLE)) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

double Valor(int h, int shift = 1)
  {
   double b[];
   if(CopyBuffer(h, 0, shift, 1, b) < 1) return EMPTY_VALUE;
   return b[0];
  }

ulong MiPosicion()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return t;
     }
   return 0;
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;

   double h = iHigh(_Symbol, PERIOD_CURRENT, 1), l = iLow(_Symbol, PERIOD_CURRENT, 1), c = iClose(_Symbol, PERIOD_CURRENT, 1);
   double h2 = iHigh(_Symbol, PERIOD_CURRENT, 2), l2 = iLow(_Symbol, PERIOD_CURRENT, 2);
   if(h <= l) return;
   double ibs = (c - l) / (h - l);
   double atr = Valor(hAtr);
   if(atr == EMPTY_VALUE || atr <= 0) return;

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      long tipo = PositionGetInteger(POSITION_TYPE);
      int velas = iBarShift(_Symbol, PERIOD_CURRENT, (datetime)PositionGetInteger(POSITION_TIME));
      bool salir = velas >= InpMaxBars
                   || (tipo == POSITION_TYPE_BUY && (ibs > InpIbsSalida || c > h2))
                   || (tipo == POSITION_TYPE_SELL && (ibs < 1.0 - InpIbsSalida || c < l2));
      if(salir) trade.PositionClose(ticket);
      return;
     }
   double ema = InpTrendEma > 0 ? Valor(hEma) : 0;
   if(ema == EMPTY_VALUE) return;
   bool largo = ibs < InpIbsEntrada && (InpTrendEma == 0 || c > ema);
   bool corto = InpCortos && ibs > 1.0 - InpIbsEntrada && (InpTrendEma == 0 || c < ema);
   if(!largo && !corto) return;

   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpAtrStopMult * atr;
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_IBS");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_IBS");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
