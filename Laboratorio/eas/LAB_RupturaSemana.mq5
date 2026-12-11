//+------------------------------------------------------------------+
//| LAB_RupturaSemana.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: la ruptura del maximo/minimo de ayer funciona (USDJPY, JP225); la
//| version semanal captura movimientos de varios dias: rompe el maximo/minimo de la
//| semana anterior -> entra a favor (una vez por semana y sentido); stop a InpStopFrac
//| del rango semanal hacia dentro (min InpStopMinAtr x ATR D1); objetivo InpObjetivoR;
//| cierre forzado el viernes a la InpCierreViernes. Se evalua en cada vela del TF.
//| Sin PST_Control: solo Strategy Tester.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: ruptura de la semana anterior ---"
input double   InpStopFrac       = 0.5;  // stop a esta fraccion del rango semanal desde el nivel roto
input double   InpStopMinAtr     = 0.5;  // stop minimo en ATR D1
input double   InpObjetivoR      = 2.0;
input int      InpCierreViernes  = 21;   // hora de servidor del cierre forzado del viernes
input group    "--- Riesgo ---"
input double   InpRiskPercent    = 0.5;
input long     InpMagic          = 902001;

CTrade   trade;
int      hAtrD1;
datetime ultimaVela = 0, semanaLargo = 0, semanaCorto = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   return hAtrD1 == INVALID_HANDLE ? INIT_FAILED : INIT_SUCCEEDED;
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
   MqlDateTime dt; TimeToStruct(TimeCurrent(), dt);

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      if(dt.day_of_week == 5 && dt.hour >= InpCierreViernes) trade.PositionClose(ticket);
      return;
     }
   if(dt.day_of_week == 5 && dt.hour >= InpCierreViernes - 2) return;   // no abre al final de la semana

   datetime semana = iTime(_Symbol, PERIOD_W1, 0);
   double hiW = iHigh(_Symbol, PERIOD_W1, 1), loW = iLow(_Symbol, PERIOD_W1, 1);
   if(hiW <= 0 || loW <= 0 || hiW <= loW) return;
   double a[]; if(CopyBuffer(hAtrD1, 0, 1, 1, a) < 1 || a[0] <= 0) return;
   double c = iClose(_Symbol, PERIOD_CURRENT, 1);
   double dist = MathMax(InpStopFrac * (hiW - loW), InpStopMinAtr * a[0]);
   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(c > hiW && semanaLargo != semana)
     {
      semanaLargo = semana;
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), NormalizeDouble(ask + InpObjetivoR * dist, dig), "LAB_RupturaSemana");
     }
   else if(c < loW && semanaCorto != semana)
     {
      semanaCorto = semana;
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), NormalizeDouble(bid - InpObjetivoR * dist, dig), "LAB_RupturaSemana");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
