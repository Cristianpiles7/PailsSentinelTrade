//+------------------------------------------------------------------+
//| LAB_ExtremoDiario.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: tras un dia de movimiento extremo (cuerpo de la vela diaria mayor que
//| K ATR) en divisas hay sobrerreaccion y el precio devuelve parte al dia siguiente.
//| Al abrir el dia siguiente entra en contra del movimiento; stop a S ATR; objetivo a
//| T ATR; salida por tiempo al cierre del dia (antes del cambio de dia del servidor),
//| para no pagar swap.
//| Se ejecuta en H1: decide en la primera vela del dia y cierra a InpCierre.
//| Sin PST_Control: solo para el Strategy Tester del Laboratorio.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: reversion tras un dia extremo ---"
input double   InpUmbralAtr     = 1.5;   // cuerpo de ayer >= esto x ATR diario
input double   InpStopAtr       = 1.0;
input double   InpObjetivoAtr   = 0.7;
input int      InpHoraEntrada   = 1;     // hora de servidor para entrar (tras el cambio de dia)
input int      InpCierre        = 22;    // hora de servidor para cerrar
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900601;

CTrade   trade;
int      hAtrD1;
datetime ultimaVela = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   return hAtrD1 == INVALID_HANDLE ? INIT_FAILED : INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtrD1); }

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
   MqlDateTime dt;
   TimeToStruct(t, dt);

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      if(dt.hour >= InpCierre) trade.PositionClose(ticket);
      return;
     }
   if(dt.hour != InpHoraEntrada) return;

   double atr[];
   if(CopyBuffer(hAtrD1, 0, 2, 1, atr) < 1 || atr[0] <= 0) return;  // ATR hasta anteayer: sin mirar el dia extremo
   double o = iOpen(_Symbol, PERIOD_D1, 1), c = iClose(_Symbol, PERIOD_D1, 1);
   double cuerpo = c - o;
   if(MathAbs(cuerpo) < InpUmbralAtr * atr[0]) return;

   bool largo = cuerpo < 0;  // en contra del dia extremo
   int    dig  = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt   = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), NormalizeDouble(ask + InpObjetivoAtr * atr[0], dig), "LAB_ExtremoDiario");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), NormalizeDouble(bid - InpObjetivoAtr * atr[0], dig), "LAB_ExtremoDiario");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
