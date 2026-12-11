//+------------------------------------------------------------------+
//| LAB_BarraInterior.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: una vela "interior" (maximo y minimo dentro de la vela anterior, la
//| "madre") es una compresion de un solo paso; la ruptura de la madre arranca un
//| movimiento. Al cerrar la vela interior se ponen dos ordenes stop en el maximo y
//| el minimo de la madre (OCO); stop al otro lado de la madre; objetivo InpObjetivoR;
//| salida por tiempo a las InpMaxVelas. Ordenes no ejecutadas caducan a las InpCaduca velas.
//| Filtro opcional: solo a favor de la EMA de tendencia (0 = sin filtro).
//| Sin ancla horaria ni simbolo fijo. Sin PST_Control: solo Strategy Tester.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: ruptura de vela interior ---"
input double   InpObjetivoR     = 2.0;
input int      InpCaduca        = 3;     // velas de vida de las ordenes stop
input int      InpMaxVelas      = 10;    // salida por tiempo
input int      InpEmaTendencia  = 0;     // 0 = sin filtro; N = solo a favor de la EMA(N)
input double   InpMadreMinAtr   = 0.5;   // la madre debe medir al menos esto x ATR
input group    "--- Riesgo ---"
input int      InpAtrPeriod     = 14;
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901801;

CTrade   trade;
int      hAtr, hEma = INVALID_HANDLE;
datetime ultimaVela = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   if(InpEmaTendencia > 0) hEma = iMA(_Symbol, PERIOD_CURRENT, InpEmaTendencia, 0, MODE_EMA, PRICE_CLOSE);
   if(hAtr == INVALID_HANDLE || (InpEmaTendencia > 0 && hEma == INVALID_HANDLE)) return INIT_FAILED;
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

void BorrarOrdenes()
  {
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong o = OrderGetTicket(i);
      if(o > 0 && OrderGetString(ORDER_SYMBOL) == _Symbol && OrderGetInteger(ORDER_MAGIC) == InpMagic)
         trade.OrderDelete(o);
     }
  }

void OnTick()
  {
   // OCO: si ya hay posicion, fuera las ordenes que queden
   ulong ticket = MiPosicion();
   if(ticket > 0) BorrarOrdenes();

   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;

   if(ticket > 0)
     {
      int velas = iBarShift(_Symbol, PERIOD_CURRENT, (datetime)PositionGetInteger(POSITION_TIME));
      if(velas >= InpMaxVelas) trade.PositionClose(ticket);
      return;
     }
   // caducidad de ordenes pendientes
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong o = OrderGetTicket(i);
      if(o > 0 && OrderGetString(ORDER_SYMBOL) == _Symbol && OrderGetInteger(ORDER_MAGIC) == InpMagic
         && iBarShift(_Symbol, PERIOD_CURRENT, (datetime)OrderGetInteger(ORDER_TIME_SETUP)) >= InpCaduca)
         trade.OrderDelete(o);
     }
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong o = OrderGetTicket(i);
      if(o > 0 && OrderGetString(ORDER_SYMBOL) == _Symbol && OrderGetInteger(ORDER_MAGIC) == InpMagic) return;
     }

   double hi1 = iHigh(_Symbol, PERIOD_CURRENT, 1), lo1 = iLow(_Symbol, PERIOD_CURRENT, 1);
   double hi2 = iHigh(_Symbol, PERIOD_CURRENT, 2), lo2 = iLow(_Symbol, PERIOD_CURRENT, 2);
   double atr = Valor(hAtr);
   if(atr == EMPTY_VALUE || atr <= 0) return;
   if(!(hi1 < hi2 && lo1 > lo2)) return;            // vela 1 interior de la 2
   double dist = hi2 - lo2;
   if(dist < InpMadreMinAtr * atr) return;

   bool permiteLargo = true, permiteCorto = true;
   if(InpEmaTendencia > 0)
     {
      double ema = Valor(hEma), c = iClose(_Symbol, PERIOD_CURRENT, 1);
      if(ema == EMPTY_VALUE) return;
      permiteLargo = c > ema; permiteCorto = c < ema;
     }
   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK), bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   if(permiteLargo && hi2 > ask)
      trade.BuyStop(lotes, NormalizeDouble(hi2, dig), _Symbol, NormalizeDouble(lo2, dig),
                    NormalizeDouble(hi2 + InpObjetivoR * dist, dig), ORDER_TIME_GTC, 0, "LAB_BarraInterior");
   if(permiteCorto && lo2 < bid)
      trade.SellStop(lotes, NormalizeDouble(lo2, dig), _Symbol, NormalizeDouble(hi2, dig),
                     NormalizeDouble(lo2 - InpObjetivoR * dist, dig), ORDER_TIME_GTC, 0, "LAB_BarraInterior");
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
